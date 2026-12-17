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

/* Community fixes: list every managed game, then walk the download →
   manifest → extract chain for the one the user picked. The backend owns
   every gate; this file only mirrors the stages it reports. */
window.FixesUI = (function() {
    'use strict';

    var _games = null;
    var _active = null;
    var _stage = '';
    var _progress = 0;
    var _manual = null;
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
        return document.getElementById('simple-fixes-shell');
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

    function head(title) {
        return '<header class="simple-panel-head">' +
            '<button class="simple-back" id="simple-fixes-back" type="button">' +
            '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M15 18l-6-6 6-6"/></svg>Back</button>' +
            '<h2>' + escapeHtml(title) + '</h2></header>';
    }

    function actions(buttons) {
        return '<div class="simple-provider-actions">' + buttons.join('') + '</div>';
    }

    function button(id, label, primary) {
        return '<button type="button" class="' + (primary ? 'simple-primary' : 'simple-secondary') +
            '" id="' + id + '">' + escapeHtml(label) + '</button>';
    }

    function statusLine(game) {
        if (!game.ready) return REASON_LABEL[game.reason] || 'Not ready';
        return game.has_fix === false ? 'No fix yet' : 'Available';
    }

    function statusChip(game) {
        var cls = game.ready ? 'is-ready'
            : 'is-waiting' + (game.reason === 'not_downloaded' ? ' is-not-downloaded' : '');
        var icon = game.ready
            ? '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4.5 12.5L9.5 17.5L19.5 7.5"/></svg>'
            : (game.reason === 'not_downloaded'
                ? '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>' : '');
        return '<span class="fixes-chip ' + cls + '">' + icon +
            escapeHtml(statusLine(game)) + '</span>';
    }

    var DISCORD_URL = 'https://discord.gg/steamidra';

    function renderList() {
        var host = shell();
        if (!host) return;
        if (!_games) {
            host.innerHTML = head('Fixes') +
                '<div class="simple-provider-status"><span class="simple-loading-spinner" aria-hidden="true"></span>' +
                '<span class="simple-provider-label">Reading your library…</span></div>';
            bindBack();
            return;
        }
        if (!_games.length) {
            host.innerHTML = head('Fixes') +
                '<p class="simple-provider-message">There are no fixes for the games you have installed. ' +
                'If you\'re having trouble running a game, join the Discord server to have it resolved.</p>' +
                actions([button('fixes-discord', 'Join the Discord server', true)]);
            bindBack();
            var discord = document.getElementById('fixes-discord');
            if (discord) discord.addEventListener('click', function() {
                Bridge.call('open_url', DISCORD_URL);
            });
            return;
        }
        var rows = _games.map(function(game) {
            var classes = 'simple-result fixes-row';
            if (!game.ready) classes += ' fixes-row-muted';
            return '<div class="' + classes + '" role="button" tabindex="0" data-app="' + escapeHtml(game.app_id) + '">' +
                '<span class="simple-result-cover"><img alt=""></span>' +
                '<span class="simple-result-text">' +
                    '<span class="simple-result-name">' + escapeHtml(game.name) + '</span>' +
                    statusChip(game) +
                '</span>' +
                '<svg class="simple-chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg>' +
            '</div>';
        }).join('');
        host.innerHTML = head('Fixes') +
            '<p class="simple-provider-message">Fixes replace files inside a game you already downloaded. ' +
            'Games that still need downloading come last.</p>' +
            '<div class="simple-results fixes-list">' + rows + '</div>';
        bindBack();
        querySelectorAll('[data-app]').forEach(function(row) {
            var img = row.querySelector('img');
            if (img) setCover(img, row.dataset.app);
            function select() {
                var appId = row.dataset.app;
                var game = null;
                _games.forEach(function(candidate) {
                    if (candidate.app_id === appId) game = candidate;
                });
                if (game) startGame(game);
            }
            row.addEventListener('click', select);
            row.addEventListener('keydown', function(event) {
                if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    select();
                }
            });
        });
    }

    function querySelectorAll(selector) {
        var host = shell();
        return host ? Array.prototype.slice.call(host.querySelectorAll(selector)) : [];
    }

    function bindBack() {
        var back = document.getElementById('simple-fixes-back');
        if (back) back.addEventListener('click', function() {
            if (_active && !_finishedStage()) {
                Bridge.call('fixes_cancel', _active.app_id);
            }
            if (_active) {
                _active = null;
                _stage = '';
                _progress = 0;
                refresh();
            } else {
                SimpleUI.closePanel();
            }
        });
    }

    function _finishedStage() {
        return _stage === 'done' || _stage === 'error' || _stage === 'cancelled';
    }

    function stepsMarkup(active) {
        var labels = ['Full download', 'Manifests', 'Apply fix'];
        return '<div class="simple-steps">' + labels.map(function(label, index) {
            var number = index + 1;
            var state = active > number ? 'Done' : (active === number ? 'In progress' : '');
            var className = 'simple-step' + (active > number ? ' done' : (active === number ? ' active' : ''));
            return '<div class="' + className + '">' +
                '<span class="simple-step-num">' + number + '</span>' +
                '<span class="simple-step-label">' + escapeHtml(label) + '</span>' +
                '<span class="simple-step-state">' + state + '</span></div>';
        }).join('') + '</div>';
    }

    function stageStep() {
        if (_stage === 'manifests') return 2;
        if (_stage === 'download_required' || _stage === 'waiting_download') {
            return _manual && _manual.reason === 'manifests' ? 2 : 1;
        }
        if (_stage === 'downloading' || _stage === 'manual_download' || _stage === 'waiting_file') return 3;
        if (_stage === 'extracting' || _stage === 'done') return 4;
        return 1;
    }

    function flowButtons() {
        var list = [];
        if (_stage === 'download_required' || _stage === 'waiting_download') {
            list.push(button('fixes-open-steam', 'Download in Steam', true));
            list.push(button('fixes-cancel', 'Cancel', false));
        } else if (_stage === 'manual_download' || _stage === 'waiting_file') {
            list.push(button('fixes-open-page', 'Open download page', true));
            list.push(button('fixes-pick-file', 'I have the file', false));
            list.push(button('fixes-cancel', 'Cancel', false));
        } else if (_stage === 'done') {
            list.push(button('fixes-start-game', 'Start game', true));
            list.push(button('fixes-back', 'Back', false));
        } else if (_stage === 'error' || _stage === 'cancelled') {
            list.push(button('fixes-close', 'Back to games', true));
        } else {
            list.push(button('fixes-cancel', 'Cancel', false));
        }
        return actions(list);
    }

    function renderFlow() {
        var host = shell();
        if (!host || !_active) return;
        var percent = Math.max(0, Math.min(100, _progress || 0));
        var bar = (percent > 0 && (_stage === 'waiting_download' || _stage === 'downloading'))
            ? '<div class="fixes-progress"><span style="width:' + percent + '%"></span></div>' : '';
        var detail = '';
        if (_stage === 'download_required') {
            detail = _manual && _manual.reason === 'manifests'
                ? 'Steam has to download the game again so its files match this fix.'
                : 'This game is not fully downloaded yet. Steam has to finish it before a fix can be applied.';
        } else if (_stage === 'manual_download' || _stage === 'waiting_file') {
            detail = 'The fix file has to be downloaded in your browser. Save it to your Downloads folder' +
                (_manual && _manual.name ? ' as <strong>' + escapeHtml(_manual.name) + '</strong>' : '') +
                ', or pick it yourself once it is ready.';
        } else if (_stage === 'done') {
            detail = 'Start the game from Steam to check that it runs.';
        }
        host.innerHTML = head(_active.name || 'Fix') +
            stepsMarkup(stageStep()) +
            '<div class="simple-provider-status fixes-status">' +
                '<span class="simple-provider-label">' + escapeHtml(_messageForStage()) + '</span>' +
            '</div>' + bar +
            (detail ? '<p class="simple-provider-message">' + detail + '</p>' : '') +
            flowButtons();
        bindBack();
        bindFlowButtons();
    }

    var _message = '';
    var _dlBytes = 0;
    var _dlTotal = 0;
    var _dlSpeed = 0;
    var _dlLastBytes = 0;
    var _dlLastAt = 0;

    function _fmtMB(bytes) {
        return (Math.max(0, bytes || 0) / 1048576).toFixed(1);
    }

    function _downloadingText() {
        var text = _message || 'Downloading the fix';
        if (_dlTotal > 0) text += ' — ' + _fmtMB(_dlBytes) + ' MB / ' + _fmtMB(_dlTotal) + ' MB';
        if (_dlSpeed > 0) text += ' - ' + _fmtMB(_dlSpeed) + ' MB/s';
        return text;
    }

    function _messageForStage() {
        if (_stage === 'download_required') return 'Waiting for the game download';
        if (_stage === 'waiting_download') return _message || 'Waiting for Steam';
        if (_stage === 'manifests') return _message || 'Preparing manifests';
        if (_stage === 'manual_download') return 'Waiting for the fix file';
        if (_stage === 'waiting_file') return _message || 'Waiting for the fix file';
        if (_stage === 'downloading') return _downloadingText();
        if (_stage === 'extracting') return _message || 'Extracting the fix';
        if (_stage === 'done') return _message || 'Fix applied';
        if (_stage === 'error') return _message || 'Something went wrong';
        if (_stage === 'cancelled') return 'Cancelled';
        return _message || 'Working…';
    }

    function bindFlowButtons() {
        var openSteam = document.getElementById('fixes-open-steam');
        if (openSteam) openSteam.addEventListener('click', function() {
            Bridge.call('fixes_open_download', _active.app_id);
            openSteam.disabled = true;
            openSteam.textContent = 'Steam is open';
        });
        var openPage = document.getElementById('fixes-open-page');
        if (openPage) openPage.addEventListener('click', function() {
            if (_manual && _manual.url) Bridge.call('open_url', _manual.url);
        });
        var pick = document.getElementById('fixes-pick-file');
        if (pick) pick.addEventListener('click', function() {
            Bridge.callSync('open_archive_dialog', function(path) {
                if (!path) return;
                Bridge.call('fixes_supply_file', _active.app_id, path);
            });
        });
        var cancel = document.getElementById('fixes-cancel');
        if (cancel) cancel.addEventListener('click', function() {
            Bridge.call('fixes_cancel', _active.app_id);
        });
        var close = document.getElementById('fixes-close');
        if (close) close.addEventListener('click', function() {
            _active = null;
            _stage = '';
            _progress = 0;
            refresh();
        });
        var startGameBtn = document.getElementById('fixes-start-game');
        if (startGameBtn) startGameBtn.addEventListener('click', function() {
            if (_active) Bridge.call('open_url', 'steam://rungameid/' + _active.app_id);
        });
        var backToFixes = document.getElementById('fixes-back');
        if (backToFixes) backToFixes.addEventListener('click', function() {
            _active = null;
            _stage = '';
            _progress = 0;
            refresh();
        });
    }

    function startGame(game) {
        _active = game;
        _stage = 'start';
        _progress = 0;
        _manual = null;
        _message = '';
        _dlBytes = 0;
        _dlTotal = 0;
        _dlSpeed = 0;
        _dlLastBytes = 0;
        _dlLastAt = 0;
        renderFlow();
        Bridge.call('fixes_start', game.app_id);
    }

    function onProgress(raw) {
        if (!_active) return;
        var data;
        try { data = JSON.parse(raw); } catch (e) { return; }
        if (String(data.app_id || '') !== String(_active.app_id)) return;
        var stage = String(data.stage || '');
        _message = String(data.message || '');
        if (typeof data.pct === 'number') _progress = data.pct;
        if (stage === 'manual_download') {
            _manual = { url: data.url || '', name: data.name || '' };
        } else if (stage === 'download_required' && data.reason === 'manifests') {
            _manual = { reason: 'manifests' };
        }
        if (typeof data.bytes_done === 'number') {
            if (stage === 'downloading' && _stage !== 'downloading') {
                _dlBytes = 0;
                _dlTotal = 0;
                _dlSpeed = 0;
                _dlLastBytes = 0;
                _dlLastAt = 0;
            }
            var now = Date.now();
            if (_dlLastAt && data.bytes_done >= _dlLastBytes && now > _dlLastAt) {
                var instant = (data.bytes_done - _dlLastBytes) / ((now - _dlLastAt) / 1000);
                _dlSpeed = _dlSpeed ? (_dlSpeed * 0.7 + instant * 0.3) : instant;
            } else if (data.bytes_done < _dlLastBytes) {
                _dlSpeed = 0;
            }
            _dlLastAt = now;
            _dlLastBytes = data.bytes_done;
            _dlBytes = data.bytes_done;
        }
        if (typeof data.bytes_total === 'number') _dlTotal = data.bytes_total;
        // The repeatable stages (polls and per-chunk download progress)
        // must not rebuild the page: a full renderFlow per chunk flickers
        // like a reload and resets scroll/button state. Update the label
        // and bar in place while the stage is unchanged; repaint only on
        // a stage change (steps/buttons differ) or when the bar first
        // appears above zero.
        var prevStage = _stage;
        _stage = stage;
        if (stage === prevStage &&
            (stage === 'waiting_download' || stage === 'waiting_file' ||
             stage === 'downloading' || stage === 'manifests')) {
            var label = document.querySelector('#simple-fixes-shell .fixes-status .simple-provider-label');
            var bar = document.querySelector('#simple-fixes-shell .fixes-progress span');
            var wantBar = typeof data.pct === 'number' && data.pct > 0 &&
                (stage === 'waiting_download' || stage === 'downloading');
            if (label && (!wantBar || bar)) {
                label.textContent = _messageForStage();
                if (bar && typeof data.pct === 'number') {
                    bar.style.width = Math.max(0, Math.min(100, data.pct)) + '%';
                }
                return;
            }
        }
        if (stage === 'start' || stage === 'manifests' || stage === 'downloading' ||
            stage === 'extracting' || stage === 'done' || stage === 'error' ||
            stage === 'cancelled' || stage === 'download_required' || stage === 'manual_download' ||
            stage === 'waiting_download' || stage === 'waiting_file') {
            renderFlow();
        }
        if (stage === 'done' || stage === 'error' || stage === 'cancelled') {
            _games = null;
        }
    }

    function refresh() {
        renderList();
        Bridge.call('fixes_list_games');
    }

    function onListTask(raw) {
        var data;
        try { data = JSON.parse(raw); } catch (e) { return; }
        if (!data || data.task !== 'fixes_list') return;
        _games = Array.isArray(data.games) ? data.games : [];
        if (_active) renderFlow(); else renderList();
    }

    function open() {
        if (!_bound) {
            _bound = true;
            Bridge.on('fixes_progress', onProgress);
            Bridge.on('task_finished', onListTask);
        }
        _active = null;
        _stage = '';
        _progress = 0;
        SimpleUI.openPanel('simple-panel-fixes');
        refresh();
    }

    return {
        open: open
    };
})();
