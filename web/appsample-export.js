// Run in the browser console on genshin-impact-map.appsample.com while signed in.
// Reads your own found list and downloads it as a file of marker ids. The sign-in token
// goes only to Google's Firestore and is not written to the file.
(async () => {
  const request = (r) => new Promise((ok, fail) => { r.onsuccess = () => ok(r.result); r.onerror = () => fail(r.error); });
  const db = await request(indexedDB.open("firebaseLocalStorageDb"));
  const rows = await request(db.transaction("firebaseLocalStorage").objectStore("firebaseLocalStorage").getAll());
  const user = rows.map((row) => row.value).find((value) => value?.uid && value?.stsTokenManager);
  if (!user) return alert("Giriş bulunamadı. Siteye Google ile giriş yapıp sayfayı yenile.");
  const url = `https://firestore.googleapis.com/v1/projects/genshin-impact/databases/(default)/documents/users/${user.uid}`;
  const response = await fetch(url, { headers: { Authorization: `Bearer ${user.stsTokenManager.accessToken}` } });
  if (!response.ok) return alert(`Okunamadı (${response.status}). Sayfayı yenileyip tekrar dene.`);
  const doc = await response.json();
  const cloud = (doc.fields?.markerIds?.arrayValue?.values ?? []).map((value) => value.stringValue);
  const local = JSON.parse(localStorage.getItem("gim-local-markers") ?? "[]").map(String);
  const ids = [...new Set([...cloud, ...local])];
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([JSON.stringify({ ids })], { type: "application/json" }));
  link.download = "appsample-found.json";
  link.click();
  alert(`${ids.length} işaret indirildi: appsample-found.json`);
})().catch((error) => alert(`Hata: ${error.message}`));
