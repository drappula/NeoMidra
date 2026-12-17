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

/* Simple UI library: every game NeoMidra added, with what Steam is doing
   with it. A row starts the game when it is installed and hands Steam the
   download when it is not. */
window.LibraryUI = (function() {
    'use strict';

    var _games = null;
    var _pendingRemoval = null;
    var _bound = false;

    var REASON_LABEL = {
        not_downloaded: 'Not downloaded',
        downloading: 'Downloading',
        update_required: 'Update needed',
        busy: 'Steam busy',
        incomplete: 'Incomplete',
        ready: 'Ready'
    };

    function escapeHtml(value) {
        return String(value == null ? '' : value).replace(/[&<>"']/g, function(ch) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
        });
    }

    function shell() {
        return document.getElementById('simple-library-shell');
    }

    function setCover(img, appId) {
        var urls = [
            'https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/' + appId + '/header.jpg',
            'https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/' + appId + '/capsule_616x353.jpg',
            'https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/' + appId + '/header.jpg'
        ];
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

    function rowLabel(game) {
        if (game.ready) return 'Ready';
        return REASON_LABEL[game.reason] || 'Not ready';
    }

    function statusChip(game) {
        var cls = game.ready ? 'is-ready'
            : 'is-waiting' + (game.reason === 'not_downloaded' ? ' is-not-downloaded' : '');
        var icon = game.ready
            ? '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4.5 12.5L9.5 17.5L19.5 7.5"/></svg>'
            : (game.reason === 'not_downloaded'
                ? '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>' : '');
        return '<span class="fixes-chip ' + cls + '">' + icon +
            escapeHtml(rowLabel(game)) + '</span>';
    }

    function head(title) {
        return '<header class="simple-panel-head">' +
            '<button class="simple-back" id="simple-library-back" type="button">' +
            '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M15 18l-6-6 6-6"/></svg>Back</button>' +
            '<h2>' + escapeHtml(title) + '</h2></header>';
    }

    function render() {
        var host = shell();
        if (!host) return;
        var header = head('Library');
        if (!_games) {
            host.innerHTML = header +
                '<div class="simple-provider-status"><span class="simple-loading-spinner" aria-hidden="true"></span>' +
                '<span class="simple-provider-label">Reading your library…</span></div>';
            bindBack();
            return;
        }
        if (!_games.length) {
            host.innerHTML = header +
                '<p class="simple-provider-message">No games added through NeoMidra yet. ' +
                'Search for a game on the home screen to add one.</p>';
            bindBack();
            return;
        }
        var rows = _games.map(function(game) {
            var classes = 'simple-result fixes-row library-row' + (game.ready ? '' : ' fixes-row-muted');
            var onlineFix = '';
            if (game.installed) {
                onlineFix = '<button type="button" class="simple-onlinefix' +
                    (game.online_fix ? ' is-on' : '') + '"' +
                    ' data-onlinefix="' + escapeHtml(game.app_id) + '"' +
                    ' aria-pressed="' + (game.online_fix ? 'true' : 'false') + '"' +
                    ' aria-label="Toggle Online Fix for ' + escapeHtml(game.name) + '"' +
                    ' data-tooltip="Adds or removes -onlinefix. Steam is closed while the flag is written.">' +
                    'Online Fix</button>';
            }
            var install = '';
            if (!game.installed) {
                install = '<button type="button" class="simple-install" data-install="' + escapeHtml(game.app_id) + '" ' +
                    'aria-label="Install ' + escapeHtml(game.name) + '" data-tooltip="Install in Steam">' +
                    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12m0 0l-4.5-4.5M12 15l4.5-4.5M4 17v2a2 2 0 002 2h12a2 2 0 002-2v-2"/></svg>' +
                '</button>';
            }
            var play = '';
            if (game.installed) {
                play = '<button type="button" class="simple-play" data-play="' + escapeHtml(game.app_id) + '" ' +
                    'aria-label="Play ' + escapeHtml(game.name) + '" data-tooltip="Play in Steam">' +
                    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14l11-7z"/></svg>' +
                '</button>';
            }
            return '<div class="' + classes + '" data-app="' + escapeHtml(game.app_id) + '">' +
                '<span class="simple-result-cover"><img alt=""></span>' +
                '<span class="simple-result-text">' +
                    '<span class="simple-result-name">' + escapeHtml(game.name) + '</span>' +
                    statusChip(game) +
                '</span>' +
                onlineFix +
                install +
                play +
                '<button type="button" class="simple-trash" data-remove="' + escapeHtml(game.app_id) + '" ' +
                    'aria-label="Remove ' + escapeHtml(game.name) + '" data-tooltip="Remove game">' +
                    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14"/></svg>' +
                '</button>' +
            '</div>';
        }).join('');
        host.innerHTML = header +
            '<div class="simple-results fixes-list">' + rows + '</div>';
        bindBack();
        bindRows();
    }

    function bindRows() {
        var host = shell();
        if (!host) return;
        Array.prototype.slice.call(host.querySelectorAll('[data-app]')).forEach(function(row) {
            var img = row.querySelector('img');
            if (img) setCover(img, row.dataset.app);
            var game = null;
            _games.forEach(function(candidate) {
                if (candidate.app_id === row.dataset.app) game = candidate;
            });
            var trash = row.querySelector('[data-remove]');
            if (trash) trash.addEventListener('click', function(event) {
                event.stopPropagation();
                if (game) showRemovePage(game);
            });
            var installBtn = row.querySelector('[data-install]');
            if (installBtn) installBtn.addEventListener('click', function(event) {
                event.stopPropagation();
                if (game) Bridge.call('open_steam_install', game.app_id);
            });
            var playBtn = row.querySelector('[data-play]');
            if (playBtn) playBtn.addEventListener('click', function(event) {
                event.stopPropagation();
                if (game) Bridge.call('open_url', 'steam://rungameid/' + game.app_id);
            });
            var onlineFix = row.querySelector('[data-onlinefix]');
            if (onlineFix) onlineFix.addEventListener('click', function(event) {
                event.stopPropagation();
                if (onlineFix.classList.contains('is-busy')) return;
                // Writing the flag needs Steam gone (it rewrites localconfig.vdf
                // on shutdown). Ask first when that would mean closing it.
                Bridge.callSync('steam_running', function(raw) {
                    if (String(raw).toLowerCase() !== 'true') {
                        runToggle(onlineFix);
                        return;
                    }
                    if (game) showSteamClosePrompt(game);
                });
            });
        });
    }

    function runToggle(button) {
        button.classList.add('is-busy');
        // The bridge closes Steam first, writes the flag, then task_finished
        // refreshes the row.
        Bridge.call('toggle_online_fix', button.dataset.onlinefix);
    }

    function showSteamClosePrompt(game) {
        var host = shell();
        if (!host) return;
        host.innerHTML = head('Online Fix') +
            '<p class="simple-provider-message">Steam must be closed to proceed.</p>' +
            '<p class="simple-provider-message">Steam keeps its per-game launch options in memory and ' +
            'rewrites them when it shuts down, so the flag cannot be saved while it is running. ' +
            'Continuing closes Steam; ' + escapeHtml(game.name) + ' can be started again right after.</p>' +
            '<div class="simple-provider-actions">' +
                '<button type="button" class="simple-secondary" id="simple-onlinefix-cancel">Cancel</button>' +
                '<button type="button" class="simple-primary" id="simple-onlinefix-confirm">Close Steam and continue</button>' +
            '</div>';
        bindBack();
        var cancel = document.getElementById('simple-onlinefix-cancel');
        if (cancel) cancel.addEventListener('click', function() { render(); });
        var confirm = document.getElementById('simple-onlinefix-confirm');
        if (confirm) confirm.addEventListener('click', function() {
            // Back to the cached list; the row flips when the task reports.
            render();
            Bridge.call('toggle_online_fix', game.app_id);
        });
    }

    function showRemovePage(game) {
        var host = shell();
        if (!host) return;
        _pendingRemoval = game;
        var optionDefs = [
            {
                mode: 'full',
                title: 'Remove everything',
                desc: 'Deletes the game files, its manifest files and its Steam entry.',
                icon: '<path d="M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14"/>'
            },
            {
                mode: 'manifests',
                title: 'Remove manifests only',
                desc: 'Removes the game from Steam and deletes its manifest files. The game files stay on disk.',
                icon: '<path d="M4 5h9l2 3h5v11H4z"/><path d="M9 13l6 0"/>'
            },
            {
                mode: 'files',
                title: 'Remove game files only',
                desc: 'Deletes the game folder and marks the game as not installed in Steam. Manifests are kept, so installing it again reuses them.',
                icon: '<path d="M3 7h6l2 3h10v9H3z"/><path d="M8 14l6 0"/>'
            }
        ];
        var options = optionDefs.map(function(option) {
            return '<div class="simple-action provider-choice" role="button" tabindex="0" data-mode="' +
                option.mode + '">' +
                '<span class="simple-action-icon" aria-hidden="true"><svg viewBox="0 0 24 24">' +
                option.icon + '</svg></span>' +
                '<span class="simple-action-body">' +
                    '<span class="simple-action-title">' + escapeHtml(option.title) + '</span>' +
                    '<span class="simple-action-desc">' + escapeHtml(option.desc) + '</span>' +
                '</span>' +
                '<svg class="simple-chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg>' +
            '</div>';
        }).join('');
        host.innerHTML = head('Remove ' + game.name) +
            '<p class="simple-provider-message">Pick how far the removal should go.</p>' +
            '<div class="provider-choices">' + options + '</div>' +
            '<div class="simple-provider-actions">' +
                '<button type="button" class="simple-secondary" id="simple-library-remove-cancel">Cancel</button>' +
            '</div>';
        var back = document.getElementById('simple-library-back');
        if (back) back.addEventListener('click', function() { SimpleUI.closePanel(); });
        Array.prototype.slice.call(host.querySelectorAll('[data-mode]')).forEach(function(choice) {
            var option = optionDefs.filter(function(candidate) {
                return candidate.mode === choice.dataset.mode;
            })[0];
            function run() {
                if (option) showRemoveConfirm(game, option);
            }
            choice.addEventListener('click', run);
            choice.addEventListener('keydown', function(event) {
                if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    run();
                }
            });
        });
        var cancel = document.getElementById('simple-library-remove-cancel');
        if (cancel) cancel.addEventListener('click', function() { render(); });
    }

    function showRemoveConfirm(game, option) {
        var host = shell();
        if (!host) return;
        _pendingRemoval = game;
        var warning = (option.mode === 'full' || option.mode === 'files')
            ? '<p class="simple-provider-message">This cannot be undone.</p>' : '';
        host.innerHTML = head('Remove ' + game.name) +
            '<p class="simple-provider-message">Are you sure you want to remove <strong>' +
                escapeHtml(game.name) + '</strong>?</p>' +
            '<p class="simple-provider-message"><strong>' + escapeHtml(option.title) + '.</strong> ' +
                escapeHtml(option.desc) + '</p>' +
            warning +
            '<div class="simple-provider-actions">' +
                '<button type="button" class="simple-secondary" id="simple-remove-confirm-cancel">Cancel</button>' +
                '<button type="button" class="simple-primary is-danger" id="simple-remove-confirm-yes">Yes, remove it</button>' +
            '</div>';
        bindBack();
        var cancel = document.getElementById('simple-remove-confirm-cancel');
        if (cancel) cancel.addEventListener('click', function() { showRemovePage(game); });
        var yes = document.getElementById('simple-remove-confirm-yes');
        if (yes) yes.addEventListener('click', function() {
            Bridge.call('delete_game', game.app_id, game.path || '', option.mode);
            _pendingRemoval = game;
        });
    }

    function applyRowState(appId, on) {
        appId = String(appId || '');
        var host = shell();
        var button = host ? host.querySelector('[data-onlinefix="' + appId + '"]') : null;
        if (button) {
            button.classList.remove('is-busy');
            button.classList.toggle('is-on', !!on);
            button.setAttribute('aria-pressed', on ? 'true' : 'false');
        }
        if (_games) {
            _games.forEach(function(game) {
                if (String(game.app_id) === appId) game.online_fix = !!on;
            });
        }
    }

    function clearBusy(appId) {
        var host = shell();
        var button = host ? host.querySelector('[data-onlinefix="' + String(appId || '') + '"]') : null;
        if (button) button.classList.remove('is-busy');
    }

    function onTask(raw) {
        var result;
        try { result = JSON.parse(raw); } catch (e) { return; }
        if (result.task === 'lc_online_fix') {
            // Only this row changes. A full refresh() would rescan every ACF
            // plus localconfig.vdf just to redraw one button.
            if (result.success && typeof result.enabled === 'boolean') {
                applyRowState(result.app_id, result.enabled);
            } else {
                clearBusy(result.app_id);
            }
            return;
        }
        if (result.task !== 'delete_game') return;
        if (!_pendingRemoval) return;
        if (String(result.app_id || '') !== String(_pendingRemoval.app_id)) return;
        _pendingRemoval = null;
        _games = null;
        // The generic task toast in app.js reports the outcome; adding one here
        // showed every removal twice.
        refresh();
    }

    function bindBack() {
        var back = document.getElementById('simple-library-back');
        if (back) back.addEventListener('click', function() { SimpleUI.closePanel(); });
    }

    function refresh() {
        render();
        Bridge.callSync('library_list_games', function(raw) {
            var rows;
            try { rows = JSON.parse(raw || '[]'); } catch (e) { rows = []; }
            _games = Array.isArray(rows) ? rows : [];
            render();
        });
    }

    function open() {
        if (!_bound) {
            _bound = true;
            Bridge.on('task_finished', onTask);
        }
        _games = null;
        _pendingRemoval = null;
        SimpleUI.openPanel('simple-panel-library');
        refresh();
    }

    return {
        open: open
    };
})();
