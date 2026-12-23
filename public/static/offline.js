(() => {
  const messages = {
    es: ["Sin conexión", "No pudimos conectarnos.", "Comprueba tu conexión a internet y vuelve a intentarlo."],
    ru: ["Нет сети", "Не удалось подключиться.", "Проверьте подключение к интернету и повторите попытку."],
    ko: ["오프라인", "연결할 수 없습니다.", "인터넷 연결을 확인하고 다시 시도하세요."],
    fr: ["Hors ligne", "Connexion impossible.", "Vérifiez votre connexion Internet et réessayez."],
    de: ["Offline", "Keine Verbindung möglich.", "Prüfe deine Internetverbindung und versuche es erneut."],
    zh: ["离线", "无法连接。", "请检查网络连接后重试。"],
    ja: ["オフライン", "接続できませんでした。", "インターネット接続を確認して、もう一度お試しください。"]
  };
  const lang = document.cookie.match(/(?:^|;\s*)dd_lang=([a-z]{2})(?:;|$)/)?.[1]
    || navigator.language.split("-")[0];
  if (!messages[lang]) return;
  const [title, heading, body] = messages[lang];
  document.documentElement.lang = lang;
  document.title = title + " - DillDrill";
  document.querySelector("h1").textContent = heading;
  document.querySelector("p").textContent = body;
})();
