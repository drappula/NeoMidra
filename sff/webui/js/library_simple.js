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
        return '<span class="fixes-chip ' + (game.ready ? 'is-ready' : 'is-waiting') + '">' +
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
            var classes = 'simple-result fixes-row' + (game.ready ? '' : ' fixes-row-muted');
            return '<div class="' + classes + '" role="button" tabindex="0" data-app="' + escapeHtml(game.app_id) + '">' +
                '<span class="simple-result-cover"><img alt=""></span>' +
                '<span class="simple-result-text">' +
                    '<span class="simple-result-name">' + escapeHtml(game.name) + '</span>' +
                    statusChip(game) +
                '</span>' +
                '<button type="button" class="simple-trash" data-remove="' + escapeHtml(game.app_id) + '" ' +
                    'aria-label="Remove ' + escapeHtml(game.name) + '" data-tooltip="Remove game">' +
                    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14"/></svg>' +
                '</button>' +
                '<svg class="simple-chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg>' +
            '</div>';
        }).join('');
        host.innerHTML = header +
            '<p class="simple-provider-message">Click a game to start it. Games Steam has not finished ' +
            'downloading open their download instead.</p>' +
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
            function activate() {
                if (!game) return;
                if (game.ready) Bridge.call('launch_game', game.app_id);
                else Bridge.call('open_steam_install', game.app_id);
            }
            row.addEventListener('click', activate);
            row.addEventListener('keydown', function(event) {
                if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    activate();
                }
            });
            var trash = row.querySelector('[data-remove]');
            if (trash) trash.addEventListener('click', function(event) {
                event.stopPropagation();
                if (game) showRemovePage(game);
            });
        });
    }

    function showRemovePage(game) {
        var host = shell();
        if (!host) return;
        _pendingRemoval = game;
        var options = [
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
        ].map(function(option) {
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
            function run() {
                Bridge.call('delete_game', game.app_id, game.path || '', choice.dataset.mode);
                _pendingRemoval = game;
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

    function onTask(raw) {
        var result;
        try { result = JSON.parse(raw); } catch (e) { return; }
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
