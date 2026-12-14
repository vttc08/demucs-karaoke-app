const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const test = require('node:test');

test('queue submission keeps the format selected by the provider', async () => {
    const queue = fs.readFileSync('static/queue.js', 'utf8');
    const manager = fs.readFileSync('static/lyrics-manager.js', 'utf8');
    const helper = queue.slice(queue.indexOf('function inferQueueConfigLyricsFormat()'), queue.indexOf('function parseQueueConfigLineLength'));
    const start = queue.indexOf('async function submitQueueItem(');
    const submit = queue.slice(start, queue.indexOf('if (queueConfigKaraokeToggle)', start));
    let payload;
    const context = vm.createContext({
        API_BASE: '', demucsHealth: {healthy: true}, modalAlignLyricsEnabled: true,
        sanitizeQueueAsName: () => '', sanitizePresenceValue: () => '', setTimeout() {},
        lyricsUIAdapter: {isFfsubsyncRequested: () => true},
        button: {classList: {add() {}, remove() {}}},
        fetch: async (url, options) => {
            if (url === '/api/queue/') payload = JSON.parse(options.body);
            return {ok: true, json: async () => ({id: 1})};
        },
    });
    vm.runInContext(manager + '\n' + helper + '\n' + submit, context);
    // Flow-style YAML is also valid JSON, so guessing the format loses the upgrade.
    context.text = JSON.stringify({version: '1.0', metadata: {}, lines: [{text: 'Hello', start_ms: 100}]});
    await vm.runInContext(`
        const lyricsManager = new LyricsManager({apiBase: ''});
        lyricsManager.setEnabled(true);
        lyricsManager.state.alternatives = [{format: 'lyricsfile', lyrics: text, is_synced: true}];
        lyricsManager.selectAlternative('lyricsfile');
        submitQueueItem({videoId: 'sample'}, button, {isKaraoke: true, lyricsEnabled: true});
    `, context);
    assert.equal(payload.lyrics_text, context.text);
    assert.equal(payload.lyrics_format, 'lyricsfile');
    assert.equal(payload.align_lyrics, false);
    assert.equal(payload.ffsubsync_lyrics, true);
});
