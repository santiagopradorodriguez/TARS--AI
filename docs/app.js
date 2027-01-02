/* TARS AI - Official Site Interactive Logic (External JS only) */

(function () {
  'use strict';

  var REPO_OWNER = 'santiagopradorodriguez';
  var REPO_NAME = 'TARS--AI';
  var EXPECTED_ASSET = 'TARS-Assistant.apk';
  var API_LATEST_URL = 'https://api.github.com/repos/' + REPO_OWNER + '/' + REPO_NAME + '/releases/latest';
  var FALLBACK_APK_URL = 'https://github.com/' + REPO_OWNER + '/' + REPO_NAME + '/releases/latest/download/' + EXPECTED_ASSET;
  var ALLOWED_DOWNLOAD_PREFIX = 'https://github.com/' + REPO_OWNER + '/' + REPO_NAME + '/releases/';

  function formatBytes(bytes) {
    if (typeof bytes !== 'number' || !isFinite(bytes) || bytes <= 0) {
      return 'APK firmado';
    }
    var mb = bytes / (1024 * 1024);
    if (mb >= 1) {
      return mb.toFixed(1) + ' MB';
    }
    return Math.round(bytes / 1024) + ' KB';
  }

  function formatReleaseDate(isoDate) {
    if (typeof isoDate !== 'string' || !isoDate) {
      return 'GitHub Releases';
    }
    var parsed = new Date(isoDate);
    if (isNaN(parsed.getTime())) {
      return 'GitHub Releases';
    }
    try {
      return new Intl.DateTimeFormat('es-ES', {
        year: 'numeric',
        month: 'short',
        day: 'numeric'
      }).format(parsed);
    } catch (_err) {
      return parsed.toISOString().slice(0, 10);
    }
  }

  function isSafeGithubDownloadUrl(url) {
    return typeof url === 'string' && url.indexOf(ALLOWED_DOWNLOAD_PREFIX) === 0;
  }

  function setApkLinks(url) {
    var safeUrl = isSafeGithubDownloadUrl(url) ? url : FALLBACK_APK_URL;
    var links = document.querySelectorAll('[data-apk-download]');
    for (var i = 0; i < links.length; i += 1) {
      links[i].setAttribute('href', safeUrl);
    }
  }

  function initReleaseLoader() {
    var versionEl = document.getElementById('release-version');
    var sizeEl = document.getElementById('release-size');
    var dateEl = document.getElementById('release-date');
    var statusEl = document.getElementById('release-status');

    if (!versionEl && !sizeEl && !dateEl) {
      return;
    }

    setApkLinks(FALLBACK_APK_URL);

    if (typeof window.fetch !== 'function') {
      return;
    }

    var controller = typeof AbortController === 'function' ? new AbortController() : null;
    var timeoutId = controller
      ? window.setTimeout(function () {
          controller.abort();
        }, 6500)
      : null;

    var fetchOpts = {
      headers: {
        Accept: 'application/vnd.github+json'
      }
    };
    if (controller) {
      fetchOpts.signal = controller.signal;
    }

    window
      .fetch(API_LATEST_URL, fetchOpts)
      .then(function (response) {
        if (!response.ok) {
          throw new Error('GitHub API status ' + response.status);
        }
        return response.json();
      })
      .then(function (release) {
        if (!release || typeof release !== 'object') {
          throw new Error('Invalid release payload');
        }

        var tag = typeof release.tag_name === 'string' && release.tag_name.trim()
          ? release.tag_name.trim()
          : 'Latest';

        var assets = Array.isArray(release.assets) ? release.assets : [];
        var apkAsset = null;
        for (var i = 0; i < assets.length; i += 1) {
          if (assets[i] && assets[i].name === EXPECTED_ASSET) {
            apkAsset = assets[i];
            break;
          }
        }
        if (!apkAsset) {
          for (var j = 0; j < assets.length; j += 1) {
            if (assets[j] && typeof assets[j].name === 'string' && assets[j].name.toLowerCase().endsWith('.apk')) {
              apkAsset = assets[j];
              break;
            }
          }
        }

        if (apkAsset && isSafeGithubDownloadUrl(apkAsset.browser_download_url)) {
          setApkLinks(apkAsset.browser_download_url);
        } else {
          setApkLinks(FALLBACK_APK_URL);
        }

        if (versionEl) {
          versionEl.textContent = tag;
        }
        if (sizeEl) {
          sizeEl.textContent = apkAsset ? formatBytes(apkAsset.size) : 'APK firmado';
        }
        if (dateEl) {
          dateEl.textContent = formatReleaseDate(release.published_at || release.created_at);
        }
        if (statusEl) {
          statusEl.textContent = 'Release oficial';
        }
      })
      .catch(function () {
        setApkLinks(FALLBACK_APK_URL);
        if (versionEl) {
          versionEl.textContent = 'Ultima release';
        }
        if (sizeEl) {
          sizeEl.textContent = 'APK firmado';
        }
        if (dateEl) {
          dateEl.textContent = 'GitHub Releases';
        }
        if (statusEl) {
          statusEl.textContent = 'Descarga directa';
        }
      })
      .finally(function () {
        if (timeoutId !== null) {
          window.clearTimeout(timeoutId);
        }
      });
  }

  function initMobileNav() {
    var toggle = document.getElementById('nav-toggle');
    var nav = document.getElementById('primary-nav');
    if (!toggle || !nav) {
      return;
    }

    function setOpen(open) {
      nav.classList.toggle('is-open', open);
      toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
    }

    toggle.addEventListener('click', function () {
      var expanded = toggle.getAttribute('aria-expanded') === 'true';
      setOpen(!expanded);
    });

    var links = nav.querySelectorAll('a');
    for (var i = 0; i < links.length; i += 1) {
      links[i].addEventListener('click', function () {
        setOpen(false);
      });
    }

    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape') {
        setOpen(false);
      }
    });
  }

  function initFaqAccordion() {
    var triggers = document.querySelectorAll('.faq-trigger');
    for (var i = 0; i < triggers.length; i += 1) {
      triggers[i].addEventListener('click', function () {
        var button = this;
        var item = button.closest('.faq-item');
        if (!item) {
          return;
        }
        var isOpen = button.getAttribute('aria-expanded') === 'true';
        button.setAttribute('aria-expanded', isOpen ? 'false' : 'true');
        item.classList.toggle('is-open', !isOpen);
      });
    }
  }

  function initCopyButtons() {
    var buttons = document.querySelectorAll('.copy-btn[data-copy-target]');
    for (var i = 0; i < buttons.length; i += 1) {
      buttons[i].addEventListener('click', function () {
        var btn = this;
        var targetId = btn.getAttribute('data-copy-target');
        var target = targetId ? document.getElementById(targetId) : null;
        if (!target) {
          return;
        }
        var text = target.textContent || '';
        if (!text.trim()) {
          return;
        }

        var markCopied = function () {
          var original = btn.getAttribute('data-label-default') || 'Copiar';
          btn.textContent = 'Copiado';
          window.setTimeout(function () {
            btn.textContent = original;
          }, 2000);
        };

        if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
          navigator.clipboard.writeText(text.trim()).then(markCopied).catch(function () {
            // Silent fallback if clipboard API is denied
          });
        }
      });
    }
  }

  function initSectionObserver() {
    var navLinks = document.querySelectorAll('#primary-nav a[href^="#"]');
    if (!navLinks.length || typeof IntersectionObserver !== 'function') {
      return;
    }

    var sectionMap = {};
    var sections = [];
    for (var i = 0; i < navLinks.length; i += 1) {
      var href = navLinks[i].getAttribute('href');
      if (href && href.length > 1) {
        var section = document.getElementById(href.slice(1));
        if (section) {
          sectionMap[section.id] = navLinks[i];
          sections.push(section);
        }
      }
    }

    if (!sections.length) {
      return;
    }

    var observer = new IntersectionObserver(
      function (entries) {
        for (var j = 0; j < entries.length; j += 1) {
          if (entries[j].isIntersecting) {
            var activeId = entries[j].target.id;
            for (var k = 0; k < navLinks.length; k += 1) {
              navLinks[k].classList.remove('is-active');
            }
            if (sectionMap[activeId]) {
              sectionMap[activeId].classList.add('is-active');
            }
          }
        }
      },
      {
        rootMargin: '-35% 0px -55% 0px',
        threshold: 0.01
      }
    );

    for (var s = 0; s < sections.length; s += 1) {
      observer.observe(sections[s]);
    }
  }

  function initPrivacyLanguageSwitcher() {
    var pills = document.querySelectorAll('.lang-pill[data-lang-view]');
    var esDoc = document.getElementById('es');
    var enDoc = document.getElementById('en');
    if (!pills.length || !esDoc || !enDoc) {
      return;
    }

    function applyView(mode, updateHash) {
      esDoc.classList.toggle('is-hidden', mode === 'en');
      enDoc.classList.toggle('is-hidden', mode === 'es');

      for (var i = 0; i < pills.length; i += 1) {
        var pillMode = pills[i].getAttribute('data-lang-view');
        var active = pillMode === mode;
        pills[i].classList.toggle('is-active', active);
        pills[i].setAttribute('aria-pressed', active ? 'true' : 'false');
      }

      if (updateHash && typeof window.history.replaceState === 'function') {
        if (mode === 'es' || mode === 'en') {
          window.history.replaceState(null, '', '#' + mode);
        } else {
          window.history.replaceState(null, '', window.location.pathname);
        }
      }
    }

    for (var i = 0; i < pills.length; i += 1) {
      pills[i].addEventListener('click', function () {
        var mode = this.getAttribute('data-lang-view') || 'all';
        applyView(mode, true);
      });
    }

    var hash = (window.location.hash || '').replace('#', '').toLowerCase();
    if (hash === 'es' || hash === 'en') {
      applyView(hash, false);
    }
  }

  document.addEventListener('DOMContentLoaded', function () {
    initMobileNav();
    initReleaseLoader();
    initFaqAccordion();
    initCopyButtons();
    initSectionObserver();
    initPrivacyLanguageSwitcher();
  });
})();
