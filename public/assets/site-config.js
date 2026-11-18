(function () {
  "use strict";

  /*
   * Central public URL configuration.
   *
   * activeOrigin is the canonical public origin used by commands and links.
   * legacyOrigin is kept only for compatibility notes and the migration plan.
   * When the legacy Pages project is retired, remove legacyOrigin after the
   * redirect has been verified for a full release cycle.
   */
  var config = {
    activeOrigin: "https://contabase.pages.dev",
    legacyOrigin: "https://get-contabase.pages.dev",
    setupPath: "/setup",
    installerContractsFrom: "v1.0.0-beta.8",
    betaManifest: "/channels/beta.json",
    stableManifest: "/channels/stable.json",
    starsManifest: "/github.json",
    releaseNotesManifest: "/channels/beta-notes.json",
    releasesUrl: "https://github.com/contabase-app/contabase/releases",
    repositoryUrl: "https://github.com/contabase-app/contabase"
  };

  window.ContaBaseSite = Object.freeze(config);
})();
