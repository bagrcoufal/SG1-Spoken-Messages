/* Add the community sender to the original SG1 Configuration page. */
(() => {
  const form = document.getElementById("config");
  if (!form) return;

  const link = document.createElement("a");
  link.textContent = "Send a message";
  link.className = "btn btn-primary";
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.hidden = true;
  form.before(link);
  let enabled = false;
  let url = "";

  function render() {
    link.hidden = true;
    try {
      const target = new URL(url);
      if (enabled === true && target.protocol === "https:" && !target.username && !target.password) {
        link.href = target.href;
        link.hidden = false;
      }
    } catch {
      link.removeAttribute("href");
    }
  }

  window.jQuery(document).on("ajaxComplete", (_event, xhr, request) => {
    const { pathname } = new URL(request.url, window.location.href);
    const data = xhr.responseJSON;
    if (!data) return;
    if (pathname === "/stargate/get/config") {
      enabled = data.audio_spoken_messages_enabled?.value;
      url = data.audio_spoken_messages_url?.value;
    } else if (pathname === "/stargate/update/config" && data.success) {
      enabled = data.results?.audio_spoken_messages_enabled ?? enabled;
      url = data.results?.audio_spoken_messages_url ?? url;
    } else {
      return;
    }
    render();
  });
})();
