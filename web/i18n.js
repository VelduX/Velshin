// Turkish is written in the page and the scripts; lang/en.json maps each Turkish text to its English.
const i18n = { language: "tr", table: {} };
const TRANSLATED_ATTRIBUTES = ["title", "placeholder", "aria-label"];

function t(text, ...values) {
  const out = (i18n.language === "en" && i18n.table[text]) || text;
  return out.replace(/\{(\d+)\}/g, (whole, index) => (values[index] ?? whole));
}

const locale = () => (i18n.language === "en" ? "en-GB" : "tr-TR");

function translateDom(root) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (node.parentElement?.closest("script, style")) continue;
    const text = node.nodeValue.trim();
    if (!text || !i18n.table[text]) continue;
    node.nodeValue = node.nodeValue.replace(text, () => i18n.table[text]);
  }
  root.querySelectorAll("*").forEach((element) => {
    TRANSLATED_ATTRIBUTES.forEach((name) => {
      const value = element.getAttribute(name)?.trim();
      if (value && i18n.table[value]) element.setAttribute(name, i18n.table[value]);
    });
  });
}

async function setLanguage(language) {
  i18n.language = language === "en" ? "en" : "tr";
  document.documentElement.lang = i18n.language;
  if (i18n.language === "tr") return;
  try {
    i18n.table = await fetch("/lang/en.json").then((r) => r.json());
  } catch {
    i18n.table = {};  // the Turkish text stays
  }
  translateDom(document.documentElement);
}
