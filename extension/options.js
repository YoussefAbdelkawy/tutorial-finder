(function () {
  "use strict";
  var lib = globalThis.TutorialFinder;
  var input = document.getElementById("site");
  var status = document.getElementById("status");

  chrome.storage.sync.get({ site: lib.DEFAULT_SITE }, function (stored) {
    input.value = lib.normalizeSite(stored.site) || lib.DEFAULT_SITE;
  });

  function save(value) {
    var site = lib.normalizeSite(value);
    if (!site) {
      status.textContent = "Use a full https address, like https://example.com";
      return;
    }
    chrome.storage.sync.set({ site: site }, function () {
      input.value = site;
      status.textContent = "Saved. Reload your YouTube tabs.";
    });
  }

  document.getElementById("save").addEventListener("click", function () { save(input.value); });
  document.getElementById("reset").addEventListener("click", function () { save(lib.DEFAULT_SITE); });
})();
