/* SAVAX floating booking button. Usage:
   <script src="https://.../static/js/savax-widget.js" data-savax-url="https://.../tu-negocio/"
           data-label="Reservar cita" data-color="#0f5ca1" data-text-color="#ffffff" data-position="right" async></script>
   Optional: data-new-tab="true" (open in a new tab), data-return="false" (don't send the current page as return point). */
(function () {
  var script = document.currentScript;
  if (!script) return;
  var url = script.getAttribute("data-savax-url");
  if (!url) return;
  var label = script.getAttribute("data-label") || "Reservar cita";
  var color = script.getAttribute("data-color") || "#0f5ca1";
  var textColor = script.getAttribute("data-text-color") || "#fff";
  var newTab = script.getAttribute("data-new-tab") === "true";
  var sendReturn = script.getAttribute("data-return") !== "false";
  function target() {
    if (!sendReturn || !window.URL) return url;
    try {
      var u = new URL(url, window.location.href);
      u.searchParams.set("return", window.location.href);
      return u.toString();
    } catch (e) {
      return url;
    }
  }
  var side = script.getAttribute("data-position") === "left" ? "left" : "right";
  function mount() {
    var a = document.createElement("a");
    a.href = target();
    if (newTab) {
      a.target = "_blank";
      a.rel = "noopener";
    }
    a.setAttribute("aria-label", label);
    a.innerHTML = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" ' +
      'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="18" rx="2"/>' +
      '<path d="M16 2v4M8 2v4M3 10h18"/></svg><span></span>';
    a.querySelector("span").textContent = label;
    var s = a.style;
    s.position = "fixed"; s.bottom = "24px"; s[side] = "24px"; s.zIndex = "2147483000";
    s.display = "inline-flex"; s.alignItems = "center"; s.gap = "8px";
    s.background = color; s.color = textColor; s.textDecoration = "none";
    s.font = "600 15px/1 system-ui,-apple-system,Segoe UI,Roboto,sans-serif";
    s.padding = "14px 20px"; s.borderRadius = "999px"; s.boxShadow = "0 8px 24px rgba(11,37,69,.25)";
    document.body.appendChild(a);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount);
  else mount();
})();
