/**
 * NeoMidra — QWebChannel Python↔JS Bridge
 * Connects to the Python WebBridge QObject via QWebChannel.
 * All slot calls are async in Qt6 — use callbacks or signals.
 */

window.Bridge = (function() {
    'use strict';

    let _py = null;
    let _ready = false;
    const _readyCallbacks = [];
    const _signalListeners = {};

    function init() {
        if (typeof QWebChannel === 'undefined') {
            console.error('[Bridge] QWebChannel not available — running outside QtWebEngine?');
            _simulateBridge();
            return;
        }
        new QWebChannel(qt.webChannelTransport, function(channel) {
            _py = channel.objects.bridge;
            if (!_py) {
                console.error('[Bridge] No "bridge" object registered in QWebChannel');
                return;
            }
            _ready = true;
            _connectSignals();
            _readyCallbacks.forEach(function(cb) { cb(_py); });
            _readyCallbacks.length = 0;
            console.log('[Bridge] Connected to Python backend');
        });
    }

    function _connectSignals() {
        var signalNames = [
            'search_results',
            'simple_search_results',
            'depot_history_results',
            'download_progress',
            'task_finished',
            'log_message',
            'lc_progress',
            'lc_version_checked',
            'manifest_runtime_ready',
            'game_branches_ready',
            'game_platforms_ready',
            'simple_notice',
            'ryuu_availability_ready',
            'simple_key_check',
            'hubcap_availability_ready',
            'download_queue_state',
            'depot_filetree_results',
            'fixes_progress'
        ];
        signalNames.forEach(function(name) {
            if (_py[name] && typeof _py[name].connect === 'function') {
                _py[name].connect(function(data) {
                    _emit(name, data);
                });
            }
        });
    }

    function onReady(callback) {
        if (_ready && _py) {
            callback(_py);
        } else {
            _readyCallbacks.push(callback);
        }
    }

    function isReady() {
        return _ready && _py !== null;
    }

    // Signal listener system
    function on(signalName, callback) {
        if (!_signalListeners[signalName]) {
            _signalListeners[signalName] = [];
        }
        _signalListeners[signalName].push(callback);
    }

    function off(signalName, callback) {
        if (!_signalListeners[signalName]) return;
        var idx = _signalListeners[signalName].indexOf(callback);
        if (idx !== -1) _signalListeners[signalName].splice(idx, 1);
    }

    function _emit(signalName, data) {
        var listeners = _signalListeners[signalName];
        if (!listeners) return;
        listeners.forEach(function(cb) {
            try { cb(data); } catch(e) { console.error('[Bridge] Signal handler error:', signalName, e); }
        });
    }

    // Call a bridge method (async slot — no return value, results via signals)
    function call(method /*, ...args */) {
        if (!_py) {
            console.warn('[Bridge] Not connected, queuing call:', method);
            var _args = arguments;
            onReady(function() { call.apply(null, _args); });
            return;
        }
        var args = Array.prototype.slice.call(arguments, 1);
        if (typeof _py[method] === 'function') {
            _py[method].apply(_py, args);
        } else {
            console.error('[Bridge] Unknown method:', method);
        }
    }

    // Call a sync bridge method (with callback — because Qt6 QWebChannel is always async)
    function callSync(method, callback) {
        if (!_py) {
            onReady(function() { callSync(method, callback); });
            return;
        }
        if (typeof _py[method] === 'function') {
            _py[method](callback);
        } else {
            console.error('[Bridge] Unknown method:', method);
        }
    }

    // Call with args + trailing callback (for sync slots with parameters)
    function callWithCallback(method /*, arg1, arg2, ..., callback */) {
        if (!_py) {
            onReady(function() { callWithCallback.apply(null, arguments); });
            return;
        }
        var args = Array.prototype.slice.call(arguments, 1);
        if (typeof _py[method] === 'function') {
            _py[method].apply(_py, args);
        } else {
            console.error('[Bridge] Unknown method:', method);
        }
    }

    // Simulation mode for development outside QtWebEngine
    function _simulateBridge() {
        console.warn('[Bridge] Running in SIMULATION mode — no Python backend');
        _py = {
            search_games: function() {},
            simple_search: function(query) {
                var pixel = 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7';
                var samples = [
                    { app_id: '400', name: 'Portal', cover: pixel, drm: true },
                    { app_id: '620', name: 'Portal 2', cover: pixel },
                    { app_id: '374040', name: 'Portal Knights', cover: pixel }
                ];
                setTimeout(function() {
                    var results = String(query).indexOf('none') === 0 ? [] : samples;
                    _emit('simple_search_results', JSON.stringify({ query: query, results: results, source: 'steam' }));
                }, 600);
            },
            fetch_depot_history: function() {},
            download_game_fastest: function() {},
            download_game_version: function() {},
            download_dlc_free: function() {},
            run_game_action: function() {},
            dlc_check_get_list: function() {},
            enqueue_dropped_blobs: function() {},
            get_platform: function(cb) { if (cb) cb('win32'); },
            is_steamos: function(cb) { if (cb) cb(''); },
            app_update_check: function(arg, cb) { if (cb) cb('{"ok":true,"update_available":false,"current":"dev","latest":"dev"}'); },
            lumacore_check_update: function() { _emit('lc_version_checked', '{"installed":"dev","latest":"dev","update_available":false}'); },
            manifest_runtime_get: function() { _emit('manifest_runtime_ready', JSON.stringify({operation: 'get', config: {enabled: false, sources: ['luatools','hubcap','ryuu'], ryuu_credential_type: 'premium'}, credentials: {}, acquisition: {state: 'unavailable', reason: 'Preview mode: no runtime connected'}})); },
            manifest_runtime_save: function() { _emit('manifest_runtime_ready', '{"operation":"save","error":"Preview mode cannot save runtime settings."}'); },
            manifest_runtime_retry: function() { _emit('manifest_runtime_ready', '{"operation":"retry","error":"Preview mode cannot queue a runtime retry."}'); },
            connect_store: function() {},
            save_ryuu_key: function() {},
            open_steam_install: function() {},
            get_all_settings: function(cb) { if (cb) cb('{}'); },
            get_installed_games_for: function(idsJson, cb) {
                setTimeout(function() {
                    var ids = [];
                    try { ids = JSON.parse(idsJson || '[]'); } catch (e) {}
                    var out = {};
                    ids.forEach(function(id) {
                        if (String(id) === '400') {
                            out[String(id)] = { installed: true, path: 'C:\\Steam\\steamapps\\common\\Portal', managed: true };
                        } else if (String(id) === '1075710') {
                            out[String(id)] = { installed: false, path: '', managed: true };
                        }
                    });
                    if (cb) cb(JSON.stringify(out));
                }, 500);
            },
            delete_game: function(appId, gamePath, mode) {
                _emit('task_finished', JSON.stringify({
                    task: 'delete_game', success: true,
                    message: mode === 'full' ? 'Game files removed.' : 'Game unregistered from Steam.',
                    app_id: String(appId)
                }));
            },
            simple_download_game: function(appId, source) {
                _emit('download_progress', JSON.stringify({
                    app_id: String(appId), status: 'Downloading Lua', progress: 0
                }));
                setTimeout(function() {
                    _emit('download_progress', JSON.stringify({
                        app_id: String(appId), status: 'Registering app ID', progress: 50
                    }));
                }, 180);
                setTimeout(function() {
                    if (String(source) === 'freelua') {
                        _emit('task_finished', JSON.stringify({
                            task: 'download_fastest', success: false,
                            message: 'Free Providers doesn\'t have this game.',
                            app_id: String(appId), source_empty: true
                        }));
                    } else {
                        _emit('task_finished', JSON.stringify({
                            task: 'download_fastest', success: true,
                            message: 'Game added.', app_id: String(appId)
                        }));
                    }
                }, 400);
            },
            simple_check_ryuu: function(appId) {
                var status = String(appId) === '5359980' ? 'missing' : 'current';
                setTimeout(function() {
                    _emit('ryuu_availability_ready', JSON.stringify({
                        app_id: String(appId), status: status
                    }));
                }, 250);
            },
            download_game_with_source: function(appId, source) {
                setTimeout(function() {
                    if (String(source) === 'freelua') {
                        _emit('task_finished', JSON.stringify({
                            task: 'download_fastest', success: false,
                            message: 'Free Providers doesn\'t have this game.',
                            app_id: String(appId), source_empty: true
                        }));
                    } else {
                        _emit('task_finished', JSON.stringify({
                            task: 'download_fastest', success: true,
                            message: 'Game added.', app_id: String(appId)
                        }));
                    }
                }, 400);
            },
            get_stored_api_key: function(cb) { if (cb) cb(''); },
            list_profiles: function(cb) { if (cb) cb('[]'); },
            switch_profile: function() {},
            save_profile: function() {},
            delete_profile: function() {},
            rename_profile: function() {},
            set_setting: function() {},
            export_settings_file: function(cb) { if (cb) cb('{"ok":false,"cancelled":true}'); },
            import_settings_file: function(cb) { if (cb) cb('{"ok":false,"cancelled":true}'); },
            import_depot_manifest_html: function(cb) { if (cb) cb('{"ok":false,"cancelled":true}'); },
            get_setting: function(key, cb) { if (cb) cb(''); },
            get_steam_libraries: function(cb) { if (cb) cb('[]'); },
            set_active_library: function() {},
            browse_ddmod_download_folder: function(cb) { if (cb) cb(''); },
            open_file_dialog: function(cb) { if (cb) cb(''); },
            open_log_window: function() {},
            open_migration_wizard: function() {},
            restart_steam: function() {},
            open_steam_install: function() {},
            refresh_library: function(cb) { if (cb) cb('[]'); },
            get_installed_games: function(cb) {
                setTimeout(function() {
                    if (cb) cb(JSON.stringify([
                        { app_id: 400, name: 'Portal', path: 'C:\\Steam\\steamapps\\common\\Portal', installed: true }
                    ]));
                }, 900);
            },
            scan_cloud_games: function() {},
            backup_cloud_save: function() {},
            restore_cloud_save: function() {},
            generate_gbe_token: function() {},
            extract_vdf_keys: function(cb) { if (cb) cb('[]'); },
            fix_game: function() {},
            revert_game: function() {},
            goldberg_status: function(appId, cb) { if (cb) cb(false); },
            get_fix_game_list: function(cb) { if (cb) cb('[]'); },
            get_applist_games: function(cb) { if (cb) cb('[]'); },
            browse_game_folder: function(cb) { if (cb) cb(''); },
            run_game_action_outside: function() {},
            open_url: function() {},
            get_cover_urls: function(ids, cb) { if (cb) cb('{}'); },
        };
        _ready = true;
        _readyCallbacks.forEach(function(cb) { cb(_py); });
        _readyCallbacks.length = 0;
    }

    return {
        init: init,
        onReady: onReady,
        isReady: isReady,
        on: on,
        off: off,
        call: call,
        callSync: callSync,
        callWithCallback: callWithCallback,
        getPy: function() { return _py; }
    };
})();

// Initialize the bridge immediately
Bridge.init();
