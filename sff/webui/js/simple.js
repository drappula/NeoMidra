/*
 * NeoMidra - Steam game setup and manifest tool
 * Copyright (c) 2025-2026 Midrag (https://github.com/Midrags)
 *
 * This file is part of NeoMidra.
 *
 * NeoMidra is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * NeoMidra is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with NeoMidra.  If not, see <https://www.gnu.org/licenses/>.
 */

window.SimpleUI = (function() {
    'use strict';

    var _mode = 'simple';
    var _panel = null;
    var _searchTimer = null;
    var _searchTimeout = null;
    var _settingsLoaded = false;
    var _provider = null;
    var _installedGames = {};
    var _lastResults = [];
    var _installPending = false;
    var _installRefreshJustDone = false;
    var _screenStack = [];
    var _currentRender = null;
    var _navDirection = 'forward';
    var _switchingProvider = false;

    function escapeHtml(value) {
        return String(value == null ? '' : value).replace(/[&<>"']/g, function(ch) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
        });
    }

    function showElement(element) {
        if (!element) return;
        element._fadeToken = (element._fadeToken || 0) + 1;
        element.classList.remove('hidden', 'simple-fading-out');
    }

    function hideElement(element, callback) {
        if (!element || element.classList.contains('hidden')) {
            if (callback) callback();
            return;
        }
        element._fadeToken = (element._fadeToken || 0) + 1;
        var token = element._fadeToken;
        element.classList.add('simple-fading-out');
        setTimeout(function() {
            if (element._fadeToken !== token) return;
            element.classList.add('hidden');
            element.classList.remove('simple-fading-out');
            if (callback) callback();
        }, 190);
    }

    function animateNavigation(element, direction) {
        if (!element) return;
        element.classList.remove('simple-nav-forward', 'simple-nav-back');
        void element.offsetWidth; // restart the animation on repeat visits
        element.classList.add(direction === 'back' ? 'simple-nav-back' : 'simple-nav-forward');
    }

    function setScreen(renderer, direction) {
        if (!renderer) return;
        var back = direction === 'back';
        if (_currentRender && !back) _screenStack.push(_currentRender);
        _currentRender = renderer;
        _navDirection = back ? 'back' : 'forward';
        renderer();
    }

    function goBackScreen() {
        if (!_screenStack.length) { closeProviderFlow(); return; }
        var renderer = _screenStack.pop();
        _currentRender = renderer;
        _navDirection = 'back';
        renderer();
    }

    function applyUIMode(mode, announce) {
        _mode = (mode === 'advanced') ? 'advanced' : 'simple';
        document.documentElement.setAttribute('data-ui-mode', _mode);
        try { localStorage.setItem('uiMode', _mode); } catch (e) {}
        // Only a deliberate switch announces a mode change; applying the
        // saved mode at startup must not start the Advanced UI tutorial.
        if (announce !== false) {
            window.dispatchEvent(new CustomEvent('ui-mode-changed', { detail: { mode: _mode } }));
        }
        if (_mode === 'simple') {
            // The tour belongs to Advanced UI; never leave it over the
            // minimalist view after a mode switch.
            var optin = document.getElementById('tutorial-optin');
            if (optin) optin.classList.add('hidden');
        } else {
            closePanel();
            setDropdown(false);
        }
    }

    function openPanel(id) {
        var next = document.getElementById(id);
        if (!next) return;
        document.querySelectorAll('.simple-panel').forEach(function(panel) {
            if (panel !== next) hideElement(panel);
        });
        showElement(next);
        animateNavigation(next, 'forward');
        document.getElementById('simple-ui').classList.add('panel-open');
        _panel = next;
        if (id === 'simple-panel-settings') loadSettings();
        var back = next.querySelector('.simple-back');
        if (back) back.focus();
    }

    function closePanel() {
        animateNavigation(document.getElementById('simple-shell'), 'back');
        document.querySelectorAll('.simple-panel').forEach(function(panel) {
            hideElement(panel);
        });
        var root = document.getElementById('simple-ui');
        if (root) root.classList.remove('panel-open');
        _panel = null;
    }

    function goAdvanced(page) {
        Bridge.call('set_ui_mode', 'advanced');
        applyUIMode('advanced');
        if (page && window.App && App.navigateTo) {
            App.navigateTo(page);
        }
    }

    function goSimple() {
        var dlg = document.getElementById('tutorial-dialog');
        if (dlg && !dlg.classList.contains('hidden') && window.Tutorial && Tutorial.finish) {
            Tutorial.finish();
        }
        Bridge.call('set_ui_mode', 'simple');
        applyUIMode('simple');
    }

    function setDropdown(open) {
        var dropdown = document.getElementById('simple-dropdown');
        var input = document.getElementById('simple-search-input');
        if (open) showElement(dropdown); else hideElement(dropdown);
        if (input) input.setAttribute('aria-expanded', open ? 'true' : 'false');
    }

    function setCover(img, appId, dataUri) {
        if (dataUri) {
            img.src = dataUri;
            return;
        }
        // The Fastly host serves the same store assets but connects far
        // quicker than Akamai from many regions; try it first.
        var urls = [
            'https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/' + appId + '/header.jpg',
            'https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/' + appId + '/capsule_616x353.jpg',
            'https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/' + appId + '/header.jpg'
        ];
        if (window.Components && Components.getCoverUrls) {
            Components.getCoverUrls(appId).forEach(function(url) {
                if (url.indexOf('library_600x900') === -1 && urls.indexOf(url) === -1) urls.push(url);
            });
        }
        var index = 0;
        function next() {
            if (index >= urls.length) {
                img.style.visibility = 'hidden';
                return;
            }
            img.src = urls[index++];
        }
        img.onerror = next;
        next();
    }

    function refreshLumacoreStatus(raw) {
        var data;
        try { data = JSON.parse(raw); } catch (e) { return; }
        var action = document.getElementById('simple-setup');
        var field = document.getElementById('simple-search-field');
        if (!action) return;
        var platform = window.App && App.getPlatform ? App.getPlatform() : 'win32';
        var needsSetup = platform === 'win32' && !data.installed;
        if (needsSetup) {
            showElement(action);
            hideElement(field);
        } else {
            hideElement(action);
            showElement(field);
        }
    }

    function onLcProgress(raw) {
        var panel = document.getElementById('simple-panel-lumacore');
        if (!panel || panel.classList.contains('hidden')) return;
        var status = document.getElementById('simple-lc-status');
        if (status) status.textContent = String(raw || '');
    }

    function onLcTask(raw) {
        var result;
        try { result = JSON.parse(raw); } catch (e) { return; }
        if (result.task !== 'auto_lc_setup') return;
        var install = document.getElementById('simple-lc-install');
        if (install) {
            install.disabled = false;
            install.textContent = 'Install';
        }
        var status = document.getElementById('simple-lc-status');
        if (status) {
            status.textContent = result.message ||
                (result.success ? 'LumaCore installed.' : 'Installation failed.');
        }
        if (result.success) {
            closePanel();
            Bridge.call('lumacore_check_update', 'force');
        }
    }

    var SAVED_KEY_MASK = '••••••••••';

    var PROVIDER_LABELS = {
        freelua: 'Free Providers', hubcap: 'Hubcap', ryuu: 'Ryuu', depotbox: 'DepotBox'
    };
    var PROVIDER_DISCORD = {
        hubcap: 'https://discord.gg/hubcapsmanifest', ryuu: 'https://discord.gg/manifests'
    };
    var KEY_GUIDES = {
        hubcap: {
            title: 'Get a Hubcap key',
            steps: [
                { text: 'Join the <strong>Hubcap Manifests</strong> Discord server.', url: 'https://discord.gg/hubcapsmanifest' },
                { text: 'Login to the <strong>Hubcap Manifests</strong> website.', url: 'https://hubcapmanifest.com/auth/discord' },
                { text: 'Open the <strong>API Keys</strong> page.', url: 'https://hubcapmanifest.com/api-keys/stats' },
                { text: 'Click <strong>Generate Key</strong>, then click <strong>Generate</strong> when prompted.' },
                { text: 'Click <strong>Copy</strong> and paste the key below.', input: true }
            ]
        },
        ryuu: {
            title: 'Get a Ryuu key',
            steps: [
                { text: "Join <strong>Ryuu's Manifests</strong> Discord server.", url: 'https://discord.gg/manifests' },
                { text: "Login to <strong>Ryuu's Manifests</strong> website.", url: 'https://generator.ryuu.lol/' },
                { text: 'Open the <strong>API</strong> page.', url: 'https://generator.ryuu.lol/api' },
                { text: 'Copy the <strong>auth_key</strong> shown in the site and paste it.', image: true, input: true }
            ]
        }
    };
    var _keyGuide = null;

    function openKeyGuide(provider) {
        var guide = KEY_GUIDES[provider];
        if (!guide) return;
        _keyGuide = { provider: provider, index: 0, key: '' };
        var title = document.getElementById('simple-key-guide-title');
        if (title) title.textContent = guide.title;
        openPanel('simple-panel-key-guide');
        renderKeyGuideSteps();
    }

    function renderKeyGuideSteps() {
        var guide = KEY_GUIDES[_keyGuide.provider];
        var content = document.getElementById('simple-key-guide-content');
        if (!content || !guide) return;
        var steps = guide.steps.map(function(step, index) {
            var markup = ['<section class="simple-key-guide-step" data-index="' + index + '">'];
            markup.push('<div class="simple-key-guide-head"><span class="simple-key-guide-num">' +
                (index + 1) + '</span><p class="simple-key-guide-text">' + step.text + '</p></div>');
            if (step.image) {
                markup.push('<div class="simple-key-guide-shot">' +
                    '<span class="simple-key-guide-shot-label">auth_key (keep private)</span>' +
                    '<span class="simple-key-guide-shot-value">your_key_here</span>' +
                    '<span class="simple-key-guide-shot-reset">Reset</span></div>');
            }
            if (step.input) {
                markup.push('<input class="simple-api-key-input" id="simple-key-guide-input" type="password" ' +
                    'autocomplete="off" spellcheck="false" placeholder="Paste your key here">' +
                    '<p class="simple-key-guide-status" id="simple-key-guide-status"></p>');
            }
            markup.push('<div class="simple-key-guide-actions">');
            if (step.url) {
                markup.push('<button class="simple-secondary" type="button" data-key-open="' +
                    escapeHtml(step.url) + '">Open</button>');
            }
            if (step.input) {
                markup.push('<button class="simple-primary" id="simple-key-guide-check" type="button">Check</button>');
            }
            markup.push('</div></section>');
            return markup.join('');
        }).join('');
        content.innerHTML = '<div class="simple-key-guide-viewport"><div class="simple-key-guide-track">' +
            steps + '</div></div>' +
            '<div class="simple-key-guide-actions simple-key-guide-nav">' +
            '<button class="simple-primary" id="simple-key-guide-next" type="button">Next</button>' +
            '<button class="simple-text-button" type="button" data-guide-cancel>Cancel</button>' +
            '</div>';
        bindKeyGuideControls();
        updateKeyGuideView();
    }

    function updateKeyGuideView() {
        var content = document.getElementById('simple-key-guide-content');
        if (!content || !_keyGuide) return;
        var viewport = content.querySelector('.simple-key-guide-viewport');
        var track = content.querySelector('.simple-key-guide-track');
        if (!viewport || !track) return;
        var cards = track.querySelectorAll('.simple-key-guide-step');
        if (!cards.length) return;
        for (var i = 0; i < cards.length; i++) {
            cards[i].classList.toggle('active', i === _keyGuide.index);
        }
        viewport.classList.toggle('at-start', _keyGuide.index === 0);
        viewport.classList.toggle('at-end', _keyGuide.index === cards.length - 1);
        var card = cards[_keyGuide.index];
        var offset = card.offsetTop - (viewport.clientHeight - card.offsetHeight) / 2;
        track.style.transform = 'translateY(' + (-offset) + 'px)';
        var next = document.getElementById('simple-key-guide-next');
        var back = document.getElementById('simple-key-guide-back');
        if (next) next.style.display = _keyGuide.index >= cards.length - 1 ? 'none' : '';
        if (back) back.disabled = _keyGuide.index === 0;
    }

    function bindKeyGuideControls() {
        var content = document.getElementById('simple-key-guide-content');
        if (!content) return;
        var next = document.getElementById('simple-key-guide-next');
        if (next) next.addEventListener('click', function() {
            var last = KEY_GUIDES[_keyGuide.provider].steps.length - 1;
            if (_keyGuide.index >= last) return;
            _keyGuide.index += 1;
            updateKeyGuideView();
        });
        var back = document.getElementById('simple-key-guide-back');
        if (back) back.onclick = function() {
            if (_keyGuide.index > 0) {
                _keyGuide.index -= 1;
                updateKeyGuideView();
            } else {
                closePanel();
            }
        };
        content.querySelectorAll('[data-key-open]').forEach(function(open) {
            open.addEventListener('click', function() { Bridge.call('open_url', open.dataset.keyOpen); });
        });
        content.querySelectorAll('[data-guide-cancel]').forEach(function(cancel) {
            cancel.addEventListener('click', closePanel);
        });
        var check = document.getElementById('simple-key-guide-check');
        if (check) check.addEventListener('click', function() {
            if (check.dataset.verified === 'true') {
                if (_keyGuide.provider === 'hubcap') Bridge.call('connect_store', _keyGuide.key);
                else Bridge.call('save_ryuu_key', _keyGuide.key);
                closePanel();
                return;
            }
            var input = document.getElementById('simple-key-guide-input');
            var value = input ? input.value.trim() : '';
            if (!value) { if (input) input.focus(); return; }
            _keyGuide.key = value;
            check.disabled = true;
            check.textContent = 'Checking…';
            Bridge.call('simple_check_key', _keyGuide.provider, value);
        });
    }

    function onKeyCheck(raw) {
        var data;
        try { data = JSON.parse(raw); } catch (e) { return; }
        if (!_keyGuide || data.provider !== _keyGuide.provider) return;
        var panel = document.getElementById('simple-panel-key-guide');
        if (!panel || panel.classList.contains('hidden')) return;
        var button = document.getElementById('simple-key-guide-check');
        if (!button) return;
        var status = document.getElementById('simple-key-guide-status');
        button.disabled = false;
        button.dataset.verified = data.ok ? 'true' : 'false';
        button.textContent = data.ok ? 'Done' : 'Check';
        if (status) {
            status.textContent = data.ok
                ? 'Key verified. Click Done to save it.'
                : 'That key was not accepted. Check it and try again.';
        }
    }

    function providerPanel() { return document.getElementById('simple-provider-panel'); }
    function providerShell() { return document.getElementById('simple-provider-shell'); }
    function isProviderActive() {
        var panel = providerPanel();
        return !!(_provider && panel && !panel.classList.contains('hidden'));
    }

    function renderProvider(content, silent) {
        var panel = providerPanel();
        var shell = providerShell();
        if (!panel || !shell) return;
        if (!silent) closePanel();
        shell.innerHTML = content;
        showElement(panel);
        if (!silent) animateNavigation(shell, _navDirection);
        document.getElementById('simple-ui').classList.add('panel-open');
        var back = document.getElementById('simple-provider-back');
        if (back) back.addEventListener('click', goBackScreen);
    }

    function providerHead(title) {
        return '<header class="simple-panel-head">' +
            '<button class="simple-back" id="simple-provider-back" type="button">' +
            '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M15 18l-6-6 6-6"/></svg>Back</button>' +
            '<h2>' + escapeHtml(title) + '</h2></header>';
    }

    function providerActions(buttons) {
        return '<div class="simple-provider-actions">' + buttons.join('') + '</div>';
    }

    function choiceRow(attribute, value, icon, title, description, extra) {
        extra = extra || {};
        var className = 'simple-action provider-choice' + (extra.cls ? ' ' + extra.cls : '');
        var disabled = extra.disabled ? ' aria-disabled="true"' : '';
        var getKey = extra.getKey
            ? '<button class="simple-get-key simple-choice-get-key" type="button" data-choice-get-key="' +
              escapeHtml(value) + '">Get key</button>'
            : '';
        return '<div class="' + className + '" role="button" tabindex="0" ' + attribute + '="' +
            escapeHtml(value) + '"' + disabled + '>' +
            '<span class="simple-action-icon" aria-hidden="true"><svg viewBox="0 0 24 24">' + icon + '</svg></span>' +
            '<span class="simple-action-body">' +
                '<span class="simple-action-title">' + escapeHtml(title) + '</span>' +
                '<span class="simple-action-desc">' + escapeHtml(description) + '</span>' +
                (extra.badge || '') + getKey +
            '</span>' +
            '<svg class="simple-chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg>' +
            '</div>';
    }

    function button(id, label, primary, danger) {
        return '<button type="button" class="' + (primary ? 'simple-primary' : 'simple-secondary') +
            (danger ? ' is-danger' : '') +
            '" id="' + id + '">' + escapeHtml(label) + '</button>';
    }

    function closeProviderFlow() {
        var panel = providerPanel();
        _screenStack = [];
        _currentRender = null;
        _navDirection = 'back';
        animateNavigation(document.getElementById('simple-shell'), 'back');
        hideElement(panel);
        document.getElementById('simple-ui').classList.remove('panel-open');
        document.querySelectorAll('.simple-result-spinner').forEach(function(spinner) {
            hideElement(spinner);
        });
        _provider = null;
    }

    function hasKey(settings, key) {
        return !!(settings[key] && String(settings[key]).trim());
    }
    function keyDead(settings, key) {
        return String(settings[key]).toLowerCase() === 'true';
    }

    function loadProviderSettings(callback) {
        Bridge.callSync('get_all_settings', function(json) {
            var settings = {};
            try { settings = JSON.parse(json || '{}'); } catch (e) {}
            callback(settings);
        });
    }

    function beginProviderFlow(game) {
        loadProviderSettings(function(settings) {
            _provider = {
                appId: String(game.app_id),
                name: String(game.name || ''),
                settings: settings,
                index: 0,
                chain: ['freelua', 'hubcap', 'ryuu'],
                attempted: {},
                ryuuStatus: null,
                ryuuCheckSent: false,
                hubcapStatus: null,
                hubcapCheckSent: false
            };
            var hub = hasKey(settings, 'morrenus_key') && !keyDead(settings, 'hubcap_key_dead');
            var ryu = hasKey(settings, 'ryuu_api_key') && !keyDead(settings, 'ryuu_key_dead');
            var depot = hasKey(settings, 'depotbox_key') && !keyDead(settings, 'depotbox_key_dead');
            if (hub) _provider.index = 1;
            else if (ryu) _provider.index = 2;
            else if (depot) { _provider.chain = ['depotbox', 'ryuu']; _provider.index = 0; }
            if (game.drm) setScreen(showDrmWarning);
            else runNextProvider();
        });
    }

    function showDrmWarning() {
        renderProvider(
            providerHead('DRM detected') +
            '<p class="simple-provider-message"><strong>' + escapeHtml(_provider.name) +
            '</strong> uses DRM software. It may need additional tinkering to start working.</p>' +
            '<p class="simple-provider-message">If you need help, join the ' +
            '<a href="https://discord.gg/steamidra" target="_blank" rel="noopener">NeoMidra Discord</a>.</p>' +
            providerActions([
                button('simple-drm-continue', 'Continue', true),
                button('simple-drm-cancel', 'Cancel', false)
            ])
        );
        document.getElementById('simple-drm-continue').addEventListener('click', runNextProvider);
        document.getElementById('simple-drm-cancel').addEventListener('click', closeProviderFlow);
    }

    function stepRow(number, label, active) {
        var state = active > number ? 'Done' : (active === number ? 'In progress' : '');
        var className = 'simple-step' + (active > number ? ' done' : (active === number ? ' active' : ''));
        return '<div class="' + className + '" id="simple-step-' + number + '">' +
            '<span class="simple-step-num">' + number + '</span>' +
            '<span class="simple-step-label">' + label + '</span>' +
            '<span class="simple-step-state">' + state + '</span></div>';
    }

    function stepsMarkup(active) {
        return '<div class="simple-steps">' +
            stepRow(1, 'Download manifests', active) +
            stepRow(2, 'Register on Steam', active) +
            stepRow(3, 'Download', active) + '</div>';
    }

    function setStep(active) {
        [1, 2, 3].forEach(function(number) {
            var row = document.getElementById('simple-step-' + number);
            if (!row) return;
            var cls = active > number ? ' done' : (active === number ? ' active' : '');
            row.className = 'simple-step' + cls;
            var state = row.querySelector('.simple-step-state');
            if (state) state.textContent = active > number ? 'Done' : (active === number ? 'In progress' : '');
        });
    }

    function showSearching(source, switching) {
        if (switching) {
            var status = document.querySelector('#simple-provider-shell .simple-provider-status');
            var label = status ? status.querySelectorAll('span')[1] : null;
            if (label) {
                label.classList.add('simple-provider-label-out');
                setTimeout(function() {
                    label.textContent = 'Searching ' + (PROVIDER_LABELS[source] || source) + '…';
                    label.classList.remove('simple-provider-label-out');
                    label.classList.add('simple-provider-label-in');
                    setTimeout(function() { label.classList.remove('simple-provider-label-in'); }, 240);
                }, 170);
            }
            return;
        }
        renderProvider(
            providerHead('Adding game') +
            '<p class="simple-provider-game">Looking for manifests for <strong>' + escapeHtml(_provider.name) + '</strong></p>' +
            '<div class="simple-provider-status"><span class="simple-loading-spinner" aria-hidden="true"></span>' +
            '<span class="simple-provider-label">Searching ' + escapeHtml(PROVIDER_LABELS[source] || source) + '…</span></div>' +
            stepsMarkup(1)
        );
    }

    function hasPaidRemaining() {
        return ['hubcap', 'ryuu'].some(function(source) {
            return !_provider.attempted[source];
        });
    }

    function showProviderChoices(silent) {
        if (!_provider.ryuuCheckSent && !_provider.attempted.ryuu) {
            _provider.ryuuCheckSent = true;
            Bridge.call('simple_check_ryuu', _provider.appId);
        }
        if (!_provider.hubcapCheckSent && hasKey(_provider.settings, 'morrenus_key')) {
            _provider.hubcapCheckSent = true;
            Bridge.call('simple_check_hubcap', _provider.appId);
        }
        var status = _provider.ryuuStatus || 'unknown';
        var hubcapStatus = _provider.hubcapStatus || 'unknown';
        var ryuu = { source: 'ryuu', title: 'Ryuu', desc: 'Supports a moderate amount of games, free' };
        var hubcap = { source: 'hubcap', title: 'Hubcap', desc: 'Largest library of games, free' };
        var freelua = { source: 'freelua', title: 'Free Providers', desc: 'Public manifests, no key needed' };
        function providerRank(source, providerStatus) {
            if (source === 'freelua') return 3;
            if (providerStatus === 'missing' || _provider.attempted[source]) return 2;
            if (providerStatus === 'current' || providerStatus === 'outdated') return 0;
            return 1;
        }
        var specs = [ryuu, hubcap, freelua].map(function(spec, index) {
            return {
                spec: spec, index: index,
                rank: providerRank(spec.source,
                    spec.source === 'ryuu' ? status : hubcapStatus)
            };
        }).sort(function(a, b) { return a.rank - b.rank || a.index - b.index; })
          .map(function(entry) { return entry.spec; });
        var choices = specs.map(function(spec) {
            var exhausted = !!_provider.attempted[spec.source];
            var choice = {
                source: spec.source, title: spec.title, desc: spec.desc,
                cls: '', badge: '', disabled: exhausted
            };
            if (exhausted) {
                choice.cls = 'exhausted';
                choice.badge = '<span class="simple-choice-status exhausted">Not on ' +
                    escapeHtml(spec.title) + '</span>';
            } else if (spec.source === 'ryuu') {
                if (status === 'current') {
                    choice.cls = 'available';
                    choice.badge = '<span class="simple-choice-status available">Available on Ryuu</span>';
                } else if (status === 'outdated') {
                    choice.cls = 'outdated';
                    choice.badge = '<span class="simple-choice-status outdated">Game will be outdated on Ryuu</span>';
                } else if (status === 'missing') {
                    choice.cls = 'missing';
                    choice.disabled = true;
                    choice.badge = '<span class="simple-choice-status missing">Not on Ryuu</span>';
                }
            } else if (spec.source === 'hubcap') {
                if (hubcapStatus === 'current') {
                    choice.cls = 'available';
                    choice.badge = '<span class="simple-choice-status available">Available on Hubcap</span>';
                } else if (hubcapStatus === 'outdated') {
                    choice.cls = 'outdated';
                    choice.badge = '<span class="simple-choice-status outdated">Game will be outdated on Hubcap</span>';
                } else if (hubcapStatus === 'missing') {
                    choice.cls = 'missing';
                    choice.disabled = true;
                    choice.badge = '<span class="simple-choice-status missing">Not on Hubcap</span>';
                }
            } else if (spec.source === 'freelua') {
                choice.cls = 'free';
            }
            if (spec.source === 'hubcap') {
                choice.getKey = !hasKey(_provider.settings, 'morrenus_key');
            } else if (spec.source === 'ryuu') {
                choice.getKey = !hasKey(_provider.settings, 'ryuu_api_key');
            }
            return choice;
        });
        function letterIcon(letter) {
            return '<text x="12" y="16.5" text-anchor="middle" font-size="13" ' +
                'font-weight="600" font-family="inherit" fill="currentColor" stroke="none">' +
                letter + '</text>';
        }
        var icons = {
            hubcap: letterIcon('H'),
            ryuu: letterIcon('R'),
            freelua: '<path d="M12 3v12m0 0l-4-4m4 4l4-4M5 19h14"/>'
        };
        var allTried = ['freelua', 'hubcap', 'ryuu'].every(function(source) {
            return !!_provider.attempted[source];
        });
        var message = allTried
            ? 'No providers have this game. You can request for this game to be added through the ' +
              '<a href="https://discord.gg/hubcapsmanifest" target="_blank" rel="noopener">HubCap Manifests</a> or ' +
              '<a href="https://discord.gg/manifests" target="_blank" rel="noopener">Ryuu Manifests</a> Discord servers.'
            : 'No available provider has found this game yet. Pick where to look next.';
        var markup = choices.map(function(choice) {
            return choiceRow('data-provider', choice.source, icons[choice.source],
                             choice.title, choice.desc, choice);
        }).join('');
        renderProvider(
            providerHead('Choose a provider') +
            '<p class="simple-provider-message">' + message + '</p>' +
            '<div class="provider-choices">' + markup + '</div>' +
            providerActions([button('simple-provider-cancel', 'Cancel', false)]),
            silent
        );
        document.querySelectorAll('[data-choice-get-key]').forEach(function(getKey) {
            getKey.addEventListener('click', function(event) {
                event.stopPropagation();
                openKeyGuide(getKey.dataset.choiceGetKey);
            });
        });
        document.querySelectorAll('.provider-choice').forEach(function(element) {
            if (element.getAttribute('aria-disabled') === 'true') return;
            function select() {
                var source = element.dataset.provider;
                var chain = ['freelua'];
                if (_provider.hubcapStatus !== 'missing') chain.push('hubcap');
                if (_provider.ryuuStatus !== 'missing') chain.push('ryuu');
                _provider.chain = chain;
                _provider.index = _provider.chain.indexOf(source);
                runNextProvider();
            }
            element.addEventListener('click', select);
            element.addEventListener('keydown', function(event) {
                if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    select();
                }
            });
        });
        document.getElementById('simple-provider-cancel').addEventListener('click', closeProviderFlow);
    }

    function onDownloadProgress(raw) {
        var payload;
        try { payload = JSON.parse(raw); } catch (e) { return; }
        if (!isProviderActive()) return;
        if (String(payload.app_id || '') !== String(_provider.appId)) return;
        var status = String(payload.status || '');
        if (/register|install|acf|library|workshop|tracker|complete|patch/i.test(status)) setStep(2);
        else if (/lua|manifest|fetch|download/i.test(status)) setStep(1);
    }

    function showNotFound(source, detail) {
        var next = _provider.chain[_provider.index + 1];
        if (!next) { setScreen(showUnavailable); return; }
        var buttons = [];
        if (next) buttons.push(button('simple-provider-next', 'Try ' + (PROVIDER_LABELS[next] || next), true));
        buttons.push(button('simple-provider-cancel', 'Cancel', false));
        renderProvider(
            providerHead('Not found') +
            '<p class="simple-provider-message">' + escapeHtml(PROVIDER_LABELS[source] || source) +
            ' doesn\'t have this game.' + (detail ? ' ' + escapeHtml(String(detail)) : '') + '</p>' +
            providerActions(buttons)
        );
        if (next) document.getElementById('simple-provider-next').addEventListener('click', advanceProvider);
        document.getElementById('simple-provider-cancel').addEventListener('click', closeProviderFlow);
    }

    function showKeyPrompt(provider) {
        var label = PROVIDER_LABELS[provider] || provider;
        var discord = PROVIDER_DISCORD[provider] || 'https://discord.gg/steamidra';
        renderProvider(
            providerHead(label + ' key') +
            '<p class="simple-provider-message">' + escapeHtml(label) +
            ' needs an API key. Get one from the <a href="' + discord +
            '" target="_blank" rel="noopener">' + escapeHtml(label) + ' Discord</a>, then paste it below.</p>' +
            '<p class="simple-provider-message">NeoMidra saves this ' + escapeHtml(label) +
            ' key for future use, so you won\'t need to enter it again.</p>' +
            '<label class="simple-provider-field">' +
            '<span>' + escapeHtml(label) + ' API key</span>' +
            '<input class="simple-provider-input" id="simple-provider-key" type="password" ' +
            'autocomplete="off" spellcheck="false" placeholder="Paste your key here" aria-label="' + escapeHtml(label) + ' API key">' +
            '</label>' +
            providerActions([
                button('simple-key-save', 'Save & search', true),
                button('simple-key-skip', 'Skip', false),
                button('simple-provider-cancel', 'Cancel', false)
            ])
        );
        document.getElementById('simple-key-save').addEventListener('click', function() {
            var input = document.getElementById('simple-provider-key');
            var value = input ? input.value.trim() : '';
            if (!value) { input.focus(); return; }
            if (provider === 'hubcap') {
                Bridge.call('connect_store', value);
                _provider.settings.morrenus_key = '[ENCRYPTED]';
                _provider.settings.hubcap_key_dead = 'False';
            } else {
                Bridge.call('save_ryuu_key', value);
                _provider.settings.ryuu_api_key = '[ENCRYPTED]';
                _provider.settings.ryuu_key_dead = 'False';
            }
            runNextProvider();
        });
        document.getElementById('simple-key-skip').addEventListener('click', advanceProvider);
        document.getElementById('simple-provider-cancel').addEventListener('click', closeProviderFlow);
    }

    function showRemovePage(game, installed) {
        var optionDefs = [
            { mode: 'full', title: 'Remove all files', desc: 'Permanently deletes the game files and its library entry. Cannot be undone.' },
            { mode: 'applist', title: 'Unregister from Steam', desc: 'Removes the game from your Steam library. The files stay on disk.' }
        ];
        var options = optionDefs.map(function(option) {
            var icon = option.mode === 'full'
                ? '<path d="M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14"/>'
                : '<path d="M10 13a5 5 0 007.54.54l3-3a5 5 0 00-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 00-7.54-.54l-3 3a5 5 0 007.07 7.07l1.71-1.71"/>';
            return choiceRow('data-mode', option.mode, icon, option.title, option.desc);
        }).join('');
        renderProvider(
            providerHead('Remove game') +
            '<p class="simple-provider-message">How do you want to remove <strong>' +
            escapeHtml(game.name || ('App ' + game.app_id)) + '</strong>?</p>' +
            '<div class="provider-choices">' + options + '</div>' +
            providerActions([button('simple-provider-cancel', 'Cancel', false)])
        );
        document.querySelectorAll('#simple-provider-shell .provider-choice').forEach(function(choice) {
            choice.addEventListener('click', function() {
                var option = optionDefs.filter(function(candidate) {
                    return candidate.mode === choice.dataset.mode;
                })[0];
                if (option) showRemoveConfirm(game, installed, option);
            });
        });
        document.getElementById('simple-provider-cancel').addEventListener('click', closeProviderFlow);
    }

    function showRemoveConfirm(game, installed, option) {
        renderProvider(
            providerHead('Remove game') +
            '<p class="simple-provider-message">Are you sure you want to remove <strong>' +
            escapeHtml(game.name || ('App ' + game.app_id)) + '</strong>?</p>' +
            '<p class="simple-provider-message"><strong>' + escapeHtml(option.title) + '.</strong> ' +
            escapeHtml(option.desc) + '</p>' +
            providerActions([
                button('simple-remove-confirm-yes', 'Yes, remove it', true, true),
                button('simple-provider-cancel', 'Cancel', false)
            ])
        );
        document.getElementById('simple-remove-confirm-yes').addEventListener('click', function() {
            Bridge.call('delete_game', String(game.app_id), String(installed.path || ''), option.mode);
            delete _installedGames[String(game.app_id)];
            closeProviderFlow();
        });
        document.getElementById('simple-provider-cancel').addEventListener('click', function() {
            showRemovePage(game, installed);
        });
    }

    function showReadyToDownload() {
        renderProvider(
            providerHead('Ready to download') +
            '<p class="simple-provider-message"><strong>' + escapeHtml(_provider.name) +
            '</strong> is registered with Steam. Open Steam to start the download.</p>' +
            stepsMarkup(3) +
            providerActions([
                button('simple-open-steam', 'Open Steam', true),
                button('simple-provider-cancel', 'Close', false)
            ])
        );
        document.getElementById('simple-open-steam').addEventListener('click', function() {
            Bridge.call('open_steam_install', _provider.appId);
            // Stay on this screen: closing it would drop the user back to
            // the home view right as Steam is opening.
            setStep(4);
            var message = document.querySelector('#simple-provider-shell .simple-provider-message');
            if (message) message.textContent = 'Steam is open. Start the download there and start playing through steam.';
            var openButton = document.getElementById('simple-open-steam');
            if (openButton) openButton.textContent = 'Open Steam again';
        });
        document.getElementById('simple-provider-cancel').addEventListener('click', closeProviderFlow);
    }

    function showUnavailable() {
        renderProvider(
            providerHead('Not available') +
            '<p class="simple-provider-message">The game you\'re searching for is not available.</p>' +
            providerActions([button('simple-provider-cancel', 'Close', true)])
        );
        document.getElementById('simple-provider-cancel').addEventListener('click', closeProviderFlow);
    }

    function advanceProvider() {
        if (!_provider) return;
        _provider.index += 1;
        _switchingProvider = true;
        runNextProvider();
    }

    function runNextProvider() {
        if (!_provider) return;
        var switching = _switchingProvider;
        _switchingProvider = false;
        if (_provider.index >= _provider.chain.length) { setScreen(showUnavailable); return; }
        var source = _provider.chain[_provider.index];
        if (_provider.attempted[source]) {
            var next = null;
            for (var i = 1; i < _provider.chain.length; i++) {
                var candidate = _provider.chain[(_provider.index + i) % _provider.chain.length];
                if (!_provider.attempted[candidate]) { next = candidate; break; }
            }
            if (!next) { setScreen(showUnavailable); return; }
            _provider.index = _provider.chain.indexOf(next);
            source = next;
        }
        var settings = _provider.settings;
        if (source === 'hubcap' && !hasKey(settings, 'morrenus_key')) {
            setScreen(function() { showKeyPrompt('hubcap'); }); return;
        }
        if (source === 'ryuu' && !hasKey(settings, 'ryuu_api_key')) {
            setScreen(function() { showKeyPrompt('ryuu'); }); return;
        }
        if (switching) {
            showSearching(source, true);
        } else {
            setScreen(function() { showSearching(source); });
        }
        Bridge.call('simple_download_game', _provider.appId, source);
    }

    function onProviderTask(raw) {
        var result;
        try { result = JSON.parse(raw); } catch (e) { return; }
        if (!isProviderActive()) return;
        if (String(result.app_id || '') !== String(_provider.appId)) return;
        if (result.task !== 'download_fastest' && result.task !== 'download_ddmod') return;
        var source = _provider.chain[_provider.index];
        if (result.success) {
            refreshInstalledGames([_provider.appId]);
            setScreen(showReadyToDownload);
            // Terminal screen: Back should leave the flow (home), not
            // return to the searching screen setScreen just stacked.
            _screenStack = [];
            return;
        }
        _provider.attempted[source] = true;
        if (result.source_empty) {
            if (source === 'ryuu') _provider.ryuuStatus = 'missing';
            if (source === 'hubcap') _provider.hubcapStatus = 'missing';
        }
        if (source === 'hubcap') {
            loadProviderSettings(function(settings) {
                if (!isProviderActive()) return;
                if (!keyDead(settings, 'hubcap_key_dead')) {
                    afterKeyedFailure(source); return;
                }
                Bridge.call('simple_remove_provider_key', 'hubcap');
                _provider.settings.morrenus_key = '';
                _provider.settings.hubcap_key_dead = 'False';
                delete _provider.attempted.hubcap;
                _provider.chain = ['freelua', 'hubcap', 'ryuu'];
                _provider.index = 1;
                setScreen(function() { showKeyPrompt('hubcap'); });
            });
            return;
        }
        afterKeyedFailure(source);
    }

    function afterKeyedFailure(source) {
        continueAfterFailure(source);
    }

    function continueAfterFailure(source) {
        if (!isProviderActive()) return;
        var settings = _provider.settings;
        var next = null;
        ['hubcap', 'ryuu'].forEach(function(provider) {
            if (next || _provider.attempted[provider]) return;
            var keyed = provider === 'hubcap'
                ? hasKey(settings, 'morrenus_key')
                : hasKey(settings, 'ryuu_api_key');
            if (keyed) next = provider;
        });
        if (next) {
            _provider.chain = ['freelua', 'hubcap', 'ryuu'];
            _provider.index = _provider.chain.indexOf(next);
            _switchingProvider = true;
            runNextProvider();
            return;
        }
        if (!_provider.attempted.freelua && source !== 'freelua') {
            _provider.chain = ['freelua', 'hubcap', 'ryuu'];
            _provider.index = 0;
            _switchingProvider = true;
            runNextProvider();
            return;
        }
        setScreen(showProviderChoices);
    }

    function onRyuuAvailability(raw) {
        var data;
        try { data = JSON.parse(raw); } catch (e) { return; }
        if (!_provider || !isProviderActive()) return;
        if (String(data.app_id || '') !== String(_provider.appId)) return;
        var status = data.status;
        if (['current', 'outdated', 'missing', 'unknown'].indexOf(status) === -1) status = 'unknown';
        _provider.ryuuStatus = status;
        if (_currentRender === showProviderChoices) showProviderChoices(true);
    }

    function onHubcapAvailability(raw) {
        var data;
        try { data = JSON.parse(raw); } catch (e) { return; }
        if (!_provider || !isProviderActive()) return;
        if (String(data.app_id || '') !== String(_provider.appId)) return;
        var status = data.status;
        if (['current', 'outdated', 'missing', 'unknown'].indexOf(status) === -1) status = 'unknown';
        _provider.hubcapStatus = status;
        if (_currentRender === showProviderChoices) showProviderChoices(true);
    }

    function renderResults(raw) {
        var data;
        try { data = JSON.parse(raw); } catch (e) { return; }
        var input = document.getElementById('simple-search-input');
        if (input && String(data.query || '').trim() !== input.value.trim()) return;
        if (data.source !== 'steam') return;
        if (_searchTimeout) { clearTimeout(_searchTimeout); _searchTimeout = null; }
        var loading = document.getElementById('simple-loading');
        hideElement(loading);
        var list = document.getElementById('simple-results');
        var empty = document.getElementById('simple-empty');
        if (!list) return;
        list.innerHTML = '';
        var games = Array.isArray(data.results) ? data.results : [];
        _lastResults = games.slice();
        if (_installRefreshJustDone) {
            _installRefreshJustDone = false;
        } else {
            refreshInstalledGames(games.map(function(game) { return String(game.app_id); }));
        }
        if (empty) {
            empty.textContent = 'No games found.';
            if (games.length) hideElement(empty); else showElement(empty);
        }
        setDropdown(true);
        games.forEach(function(game) {
            var row = document.createElement('div');
            row.className = 'simple-result';
            row.setAttribute('role', 'option');
            row.setAttribute('tabindex', '0');
            var installed = _installedGames[String(game.app_id)];
            row.innerHTML =
                '<span class="simple-result-cover"><img alt=""></span>' +
                '<span class="simple-result-text">' +
                    '<span class="simple-result-name">' + escapeHtml(game.name || 'Game ' + game.app_id) + '</span>' +
                    '<span class="simple-result-id">' + escapeHtml(game.app_id || '') + '</span>' +
                '</span>' +
                (game.drm ? '<span class="simple-badge-drm">DRM</span>' : '') +
                (installed ? '<button type="button" class="simple-remove">Remove</button>' : '') +
                '<span class="simple-result-spinner hidden" aria-hidden="true"></span>';
            var img = row.querySelector('img');
            setCover(img, game.app_id, game.cover);
            var removeButton = row.querySelector('.simple-remove');
            if (removeButton) removeButton.addEventListener('click', function(ev) {
                ev.stopPropagation();
                setScreen(function() { showRemovePage(game, installed); });
            });
            row.addEventListener('keydown', function(ev) {
                if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); row.click(); }
            });
            row.addEventListener('click', function() {
                var spinner = row.querySelector('.simple-result-spinner');
                showElement(spinner);
                // Let the spinner paint before the dialog does its metadata
                // lookups; the modal itself is shown first by showDownloadModal.
                setTimeout(function() {
                    setDropdown(false);
                    beginProviderFlow(game);
                    // The spinner stays until the results are replaced; the
                    // row sits behind the modal while metadata finishes.
                }, 100);
            });
            list.appendChild(row);
        });
    }

    function runSearch(query) {
        var q = String(query || '').trim();
        var list = document.getElementById('simple-results');
        var empty = document.getElementById('simple-empty');
        var loading = document.getElementById('simple-loading');
        if (_searchTimeout) { clearTimeout(_searchTimeout); _searchTimeout = null; }
        if (!q) {
            if (list) list.innerHTML = '';
            hideElement(empty);
            hideElement(loading);
            setDropdown(false);
            return;
        }
        if (list) list.innerHTML = '';
        hideElement(empty);
        showElement(loading);
        setDropdown(true);
        _searchTimeout = setTimeout(function() {
            hideElement(loading);
            if (empty) {
                empty.textContent = 'Steam did not respond. Try again.';
                showElement(empty);
            }
            _searchTimeout = null;
        }, 30000);
        Bridge.call('simple_search', q);
    }

    function refreshKeyStates() {
        loadProviderSettings(function(settings) {
            var hub = document.getElementById('simple-hubcap-key-state');
            var ryu = document.getElementById('simple-ryuu-key-state');
            if (hub) {
                var saved = hasKey(settings, 'morrenus_key');
                hub.textContent = saved ? 'Saved' : 'Not set';
                hub.classList.toggle('set', saved);
                var hubInput = document.getElementById('simple-hubcap-key-input');
                if (hubInput && saved && (!hubInput.value || hubInput.value === SAVED_KEY_MASK)) {
                    hubInput.value = SAVED_KEY_MASK;
                } else if (hubInput && !saved && hubInput.value === SAVED_KEY_MASK) {
                    hubInput.value = '';
                }
            }
            if (ryu) {
                var savedRyu = hasKey(settings, 'ryuu_api_key');
                ryu.textContent = savedRyu ? 'Saved' : 'Not set';
                ryu.classList.toggle('set', savedRyu);
                var ryuInput = document.getElementById('simple-ryuu-key-input');
                if (ryuInput && savedRyu && (!ryuInput.value || ryuInput.value === SAVED_KEY_MASK)) {
                    ryuInput.value = SAVED_KEY_MASK;
                } else if (ryuInput && !savedRyu && ryuInput.value === SAVED_KEY_MASK) {
                    ryuInput.value = '';
                }
            }
        });
    }

    function onProviderKeyTask(raw) {
        var result;
        try { result = JSON.parse(raw); } catch (e) { return; }
        if (result.task === 'api_key_connected' || result.task === 'ryuu_key_saved' ||
            result.task === 'simple_provider_key_removed' || result.task === 'store_connect') {
            refreshKeyStates();
        }
    }

    function setSwitchState(sw, on) {
        sw.classList.toggle('is-on', !!on);
        sw.setAttribute('aria-checked', on ? 'true' : 'false');
    }

    function loadSettings() {
        refreshKeyStates();
        if (_settingsLoaded) return;
        _settingsLoaded = true;
        document.querySelectorAll('.simple-switch[data-setting]').forEach(function(sw) {
            var key = sw.dataset.setting;
            var defaultOn = sw.dataset.defaultOn === 'true';
            Bridge.callWithCallback('get_setting', key, function(value) {
                var on = (value === '' || value == null) ? defaultOn : value === 'True';
                setSwitchState(sw, sw.dataset.invert === 'true' ? !on : on);
            });
        });
    }

    function refreshInstalledGames(ids) {
        if (!ids || !ids.length || _installPending) return;
        _installPending = true;
        Bridge.callWithCallback('get_installed_games_for', JSON.stringify(ids), function(json) {
            _installPending = false;
            var map = {};
            try { map = JSON.parse(json || '{}'); } catch (e) {}
            Object.keys(map).forEach(function(appId) {
                var entry = map[appId];
                if (entry && (entry.installed || entry.managed)) _installedGames[appId] = entry;
                else delete _installedGames[appId];
            });
            // Redraw so Remove buttons appear once ownership is known.
            if (_lastResults.length) {
                var input = document.getElementById('simple-search-input');
                _installRefreshJustDone = true;
                renderResults(JSON.stringify({
                    query: input ? input.value : '',
                    results: _lastResults,
                    source: 'steam'
                }));
            }
        });
    }

    // Wheel easing done right: one rAF loop that keeps a single target, so
    // repeated wheel events extend the same animation instead of restarting
    // it. The scrollers use scroll-behavior: auto, so these writes are
    // instant and nothing fights the loop.
    function enableSmoothWheel(element) {
        if (!element || element._smoothWheel) return;
        element._smoothWheel = true;
        var target = null;
        var rafId = 0;
        var MAX_STEP = 96;

        function limit() {
            return Math.max(0, element.scrollHeight - element.clientHeight);
        }

        function animate() {
            var current = element.scrollTop;
            var delta = target - current;
            if (Math.abs(delta) < 0.6) {
                element.scrollTop = target;
                rafId = 0;
                return;
            }
            element.scrollTop = current + delta * 0.22;
            rafId = requestAnimationFrame(animate);
        }

        element.addEventListener('wheel', function(ev) {
            if (ev.ctrlKey) return; // pinch-zoom is not ours
            var max = limit();
            if (max <= 0) return;
            ev.preventDefault();
            var amount = ev.deltaY;
            if (ev.deltaMode === 1) amount *= 16;
            else if (ev.deltaMode === 2) amount *= element.clientHeight;
            amount = Math.max(-MAX_STEP, Math.min(MAX_STEP, amount));
            if (!rafId) target = element.scrollTop;
            target = Math.max(0, Math.min(max, target + amount));
            if (!rafId) rafId = requestAnimationFrame(animate);
        }, { passive: false });

        element.addEventListener('scroll', function() {
            if (!rafId) target = element.scrollTop;
        });
    }

    function init() {
        var root = document.getElementById('simple-ui');
        if (!root) return;

        enableSmoothWheel(document.getElementById('simple-dropdown'));
        document.querySelectorAll('.simple-panel').forEach(enableSmoothWheel);

        var platform = window.App && App.getPlatform ? App.getPlatform() : 'win32';
        var searchField = document.getElementById('simple-search-field');
        if (platform === 'win32' && searchField) searchField.classList.add('hidden');

        var setup = document.getElementById('simple-setup');
        if (setup) setup.addEventListener('click', function() {
            openPanel('simple-panel-lumacore');
        });
        var lcInstall = document.getElementById('simple-lc-install');
        if (lcInstall) lcInstall.addEventListener('click', function() {
            Bridge.callWithCallback('get_setting', 'steam_path', function(steamPath) {
                lcInstall.disabled = true;
                lcInstall.textContent = 'Installing…';
                var status = document.getElementById('simple-lc-status');
                if (status) status.textContent = 'Installing LumaCore…';
                Bridge.call('install_lumacore', steamPath || '', 'release');
            });
        });
        var lcCancel = document.getElementById('simple-lc-cancel');
        if (lcCancel) lcCancel.addEventListener('click', closePanel);
        document.querySelectorAll('.simple-faq-q').forEach(function(question) {
            question.addEventListener('click', function() {
                var item = question.closest('.simple-faq-item');
                if (!item) return;
                var open = !item.classList.contains('open');
                document.querySelectorAll('.simple-faq-item').forEach(function(other) {
                    other.classList.remove('open');
                    var button = other.querySelector('.simple-faq-q');
                    if (button) button.setAttribute('aria-expanded', 'false');
                });
                if (open) {
                    item.classList.add('open');
                    question.setAttribute('aria-expanded', 'true');
                }
            });
        });
        var settings = document.getElementById('simple-settings');
        if (settings) settings.addEventListener('click', function() { openPanel('simple-panel-settings'); });
        var fixes = document.getElementById('simple-fixes');
        if (fixes) fixes.addEventListener('click', function() {
            if (window.FixesUI) FixesUI.open();
        });
        var discord = document.getElementById('simple-discord');
        if (discord) discord.addEventListener('click', function() {
            Bridge.call('open_url', 'https://discord.gg/steamidra');
        });
        var library = document.getElementById('simple-library');
        if (library) library.addEventListener('click', function() {
            if (window.LibraryUI) LibraryUI.open();
        });
        var advanced = document.getElementById('simple-advanced');
        if (advanced) advanced.addEventListener('click', function() { goAdvanced(); });
        var simpleBtn = document.getElementById('btn-simple-ui');
        if (simpleBtn) simpleBtn.addEventListener('click', goSimple);
        var allSettings = document.getElementById('simple-all-settings');
        if (allSettings) allSettings.addEventListener('click', function() { goAdvanced('settings'); });

        document.querySelectorAll('[data-simple-back]').forEach(function(btn) {
            btn.addEventListener('click', closePanel);
        });

        // Esc acts as the visible Back button: close the search dropdown,
        // step back in the provider flow, or close the open panel.
        document.addEventListener('keydown', function(ev) {
            if (ev.key !== 'Escape' || _mode !== 'simple') return;
            var dropdown = document.getElementById('simple-dropdown');
            if (dropdown && !dropdown.classList.contains('hidden')) {
                setDropdown(false);
                return;
            }
            var provider = providerPanel();
            if (provider && !provider.classList.contains('hidden')) {
                var providerBack = document.getElementById('simple-provider-back');
                if (providerBack) providerBack.click();
                else goBackScreen();
                return;
            }
            if (_panel) {
                var back = _panel.querySelector('.simple-back');
                if (back) back.click();
                else closePanel();
            }
        });

        var input = document.getElementById('simple-search-input');
        if (input) input.addEventListener('input', function() {
            if (_searchTimer) clearTimeout(_searchTimer);
            var value = input.value;
            _searchTimer = setTimeout(function() { runSearch(value); }, 120);
        });

        if (input) input.addEventListener('keydown', function(ev) {
            if (ev.key === 'Escape') setDropdown(false);
        });

        window.addEventListener('resize', function() {
            var panel = document.getElementById('simple-panel-key-guide');
            if (panel && !panel.classList.contains('hidden')) updateKeyGuideView();
        });

        document.querySelectorAll('[data-get-key]').forEach(function(getKey) {
            getKey.addEventListener('click', function() { openKeyGuide(getKey.dataset.getKey); });
        });

        // The whole row is the hit target. The switch has no handler of its
        // own: its click bubbles here, so one click never toggles twice.
        document.querySelectorAll('.simple-toggle-row').forEach(function(row) {
            var sw = row.querySelector('.simple-switch[data-setting]');
            if (!sw) return;
            row.addEventListener('click', function() {
                var on = !sw.classList.contains('is-on');
                setSwitchState(sw, on);
                var value = on;
                if (sw.dataset.invert === 'true') value = !value;
                Bridge.call('set_setting', sw.dataset.setting, value ? 'True' : 'False');
            });
        });

        [['hubcap', 'connect_store'], ['ryuu', 'save_ryuu_key']].forEach(function(spec) {
            var input = document.getElementById('simple-' + spec[0] + '-key-input');
            var add = document.getElementById('simple-' + spec[0] + '-key-add');
            var remove = document.getElementById('simple-' + spec[0] + '-key-remove');
            if (input) input.addEventListener('focus', function() {
                if (input.value === SAVED_KEY_MASK) input.value = '';
            });
            if (add) add.addEventListener('click', function() {
                var value = input ? input.value.trim() : '';
                if (value === SAVED_KEY_MASK) return;
                if (!value) { if (input) input.focus(); return; }
                Bridge.call(spec[1], value);
                input.value = '';
            });
            if (remove) remove.addEventListener('click', function() {
                Bridge.call('simple_remove_provider_key', spec[0]);
                if (input) input.value = '';
            });
        });

        Bridge.on('simple_notice', function(message) {
            var notice = document.getElementById('simple-notice');
            var text = document.getElementById('simple-notice-text');
            if (!notice) return;
            if (text) text.textContent = String(message || '');
            showElement(notice);
        });
        var noticeClose = document.getElementById('simple-notice-close');
        if (noticeClose) noticeClose.addEventListener('click', function() {
            hideElement(document.getElementById('simple-notice'));
        });

        Bridge.on('simple_search_results', renderResults);
        Bridge.on('task_finished', onProviderTask);
        Bridge.on('task_finished', onProviderKeyTask);
        Bridge.on('ryuu_availability_ready', onRyuuAvailability);
        Bridge.on('simple_key_check', onKeyCheck);
        Bridge.on('hubcap_availability_ready', onHubcapAvailability);
        Bridge.on('download_progress', onDownloadProgress);
        Bridge.on('lc_version_checked', refreshLumacoreStatus);
        Bridge.on('lc_progress', onLcProgress);
        Bridge.on('task_finished', onLcTask);

        Bridge.callSync('get_ui_mode', function(mode) { applyUIMode(mode || 'simple', false); });
        Bridge.call('lumacore_check_update', '');
    }

    function syncUIMode(mode) {
        applyUIMode(mode, false);
    }

    return {
        init: init,
        applyUIMode: applyUIMode,
        syncUIMode: syncUIMode,
        isProviderActive: isProviderActive,
        goAdvanced: goAdvanced,
        goSimple: goSimple,
        openPanel: openPanel,
        closePanel: closePanel
    };
})();
