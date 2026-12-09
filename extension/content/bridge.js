/* AI招聘助手 V6.0 - 本地页面 ↔ 插件桥
   只转发白名单动作；不接收任意代码/URL。 */
(function () {
  "use strict";
  if (window.__aiBossBridgeV6) return;
  window.__aiBossBridgeV6 = true;

  var ALLOWED = {
    BOSS_LOCATE: true,
    BOSS_OPEN_RESUME: true,
    BOSS_PREFILL: true,
    BOSS_SCAN: true,
    BOSS_SNAPSHOT_ALL: true
  };

  window.addEventListener("message", function (event) {
    if (event.source !== window) return;
    if (event.origin !== location.origin) return;
    var msg = event.data;
    if (!msg || msg.__aiBoss !== true || !msg.type || !ALLOWED[msg.type]) return;
    var requestId = String(msg.requestId || "");
    var payload = msg.payload && typeof msg.payload === "object" ? msg.payload : {};
    try {
      chrome.runtime.sendMessage({ type: msg.type, payload: payload }, function (res) {
        var out = { __aiBossResult: true, requestId: requestId };
        if (chrome.runtime.lastError) {
          out.ok = false;
          out.error = chrome.runtime.lastError.message;
        } else if (res && typeof res === "object") {
          for (var k in res) { if (res.hasOwnProperty(k)) out[k] = res[k]; }
        } else {
          out.ok = false;
          out.error = "插件无响应";
        }
        window.postMessage(out, location.origin);
      });
    } catch (e) {
      window.postMessage({
        __aiBossResult: true, requestId: requestId, ok: false, error: String(e)
      }, location.origin);
    }
  }, false);
})();
