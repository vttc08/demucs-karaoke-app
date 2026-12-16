/**
 * Lyrics Manager - Core logic for lyrics resolution, format detection, and state management
 * 
 * This module handles all lyrics operations independent of DOM or UI concerns.
 * It can be instantiated per-context (queue modal, upload form, media edit modal) to manage state atomically.
 * 
 * Usage:
 *   const lyricsManager = new LyricsManager({ apiBase: window.KaraokeURLs.basePath });
 *   await lyricsManager.resolve({ title: 'Song', artist: 'Artist' });
 *   const state = lyricsManager.getState();
 */

class LyricsManager {
  constructor(options = {}) {
    this.apiBase = options.apiBase ?? (window.KaraokeURLs?.basePath || "");
    this.requestId = 0;
    this.abortController = null;
    
    this.state = {
      lyricsEnabled: false,
      lyricsState: 'idle',
      provider: '',
      isSynced: false,
      format: 'txt',
      text: '',
      alternatives: [],
      title: '',
      artist: '',
      youtubeTitle: '',
      channel: '',
      durationSeconds: null,
      alignLyricsRequested: false,
      whisperxAlignLanguageOverride: '',
      processLyricsLines: false,
      maxLineLength: 36,
      maxLineLengthCjk: 12,
    };
    
    this.listeners = [];
  }

  /**
   * Subscribe to state change events
   */
  on(callback) {
    this.listeners.push(callback);
    return () => {
      this.listeners = this.listeners.filter(cb => cb !== callback);
    };
  }

  /**
   * Notify all listeners of state change
   */
  notifyListeners() {
    this.listeners.forEach(cb => cb(this.state));
  }

  /**
   * Get current state (immutable snapshot)
   */
  getState() {
    return { ...this.state };
  }

  /**
   * Set enabled state and reset lyrics if disabling
   */
  setEnabled(enabled) {
    this.state.lyricsEnabled = enabled;
    if (enabled) {
      // Synced LRC is the safe default and can be sent through WhisperX.
      this.state.alignLyricsRequested = true;
    }
    if (!enabled) {
      this.reset();
    }
    this.notifyListeners();
  }

  /**
   * Reset lyrics state (called when lyrics are disabled or modal is closed)
   */
  reset() {
    this.cancelInFlight();
    this.state.lyricsState = 'idle';
    this.state.provider = '';
    this.state.isSynced = false;
    this.state.format = 'txt';
    this.state.text = '';
    this.state.alternatives = [];
    this.state.title = '';
    this.state.artist = '';
    this.state.youtubeTitle = '';
    this.state.channel = '';
    this.state.durationSeconds = null;
    this.state.alignLyricsRequested = false;
    this.state.whisperxAlignLanguageOverride = '';
    this.state.processLyricsLines = false;
    this.state.maxLineLength = 36;
    this.state.maxLineLengthCjk = 12;
    this.notifyListeners();
  }

  /**
   * Cancel any in-flight lyrics resolution request
   */
  cancelInFlight() {
    if (this.abortController) {
      this.abortController.abort();
      this.abortController = null;
    }
    if (this.state.lyricsState === 'loading') {
      this.requestId += 1;
    }
  }

  /**
   * Infer lyrics format from text content
   * Returns 'lrc' if synced (contains [MM:SS.mmm] timestamps), otherwise 'txt'
   */
  static isWordSyncedFormat(format) {
    // Word-timed transport formats (see services/timed_lyrics_formats.py): saved as
    // canonical JSON, and they skip WhisperX alignment.
    return format === 'ttml' || format === 'lyricsfile';
  }

  static inferFormat(text) {
    const trimmed = (text || '').trim();
    if (!trimmed) return 'txt';
    if (/^version:\s*['"]?1\.0['"]?\s*$/m.test(trimmed) && /^metadata:[ \t]*(?:\{|$)/m.test(trimmed)) {
      return 'lyricsfile';
    }
    if (/^\[\d{1,2}:\d{2}(?:\.\d{1,3})?\]/m.test(trimmed)) {
      return 'lrc';
    }
    if (trimmed.startsWith('<')) {
      try {
        const parser = new DOMParser();
        const doc = parser.parseFromString(trimmed, 'application/xml');
        if (!doc.querySelector('parsererror')) {
          return 'ttml';
        }
      } catch (_error) {
        // Fall back to text when XML parsing is unavailable.
      }
    }
    if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
      try {
        const parsed = JSON.parse(trimmed);
        if (Array.isArray(parsed) || (parsed && typeof parsed === 'object')) {
          return 'json';
        }
      } catch (_error) {
        // Fall back to plain text.
      }
    }
    return 'txt';
  }

  /**
   * Infer lyrics format from a filename.
   */
  static inferFormatFromFilename(filename) {
    const lower = String(filename || '').toLowerCase();
    if (lower.endsWith('.json')) return 'json';
    if (lower.endsWith('.lrc')) return 'lrc';
    if (lower.endsWith('.ttml')) return 'ttml';
    if (lower.endsWith('.yaml') || lower.endsWith('.yml')) return 'lyricsfile';
    return 'txt';
  }

  /**
   * Map a lyrics format to a compact display label.
   */
  static getFormatLabel(format) {
    switch (format) {
      case 'json':
        return LyricsManager.t('lyrics.synced');
      case 'lrc':
        return LyricsManager.t('lyrics.timed');
      case 'ttml':
      case 'lyricsfile':
        return LyricsManager.t('lyrics.timed');
      case 'txt':
        return LyricsManager.t('lyrics.plain');
      default:
        return LyricsManager.t('common.unknown');
    }
  }

  /**
   * Get lyrics submission text (current text in editor)
   */
  getSubmissionText() {
    return (this.state.text || '').trim();
  }

  /**
   * Check if user has provided manual lyrics
   */
  hasManualLyrics() {
    return Boolean(this.getSubmissionText());
  }

  /**
   * Set manual lyrics text (from editor or upload)
   */
  setManualLyrics(text, providerInfo = '') {
    this.setLyricsDraft(text, providerInfo, { lyricsState: 'manual' });
  }

  /**
   * Set lyrics content without forcing a backend-save workflow.
   */
  setLyricsDraft(text, providerInfo = '', options = {}) {
    this.cancelInFlight();
    const trimmedText = (text || '').trim();
    const format = options.format || LyricsManager.inferFormat(trimmedText);
    this.state.text = trimmedText;
    this.state.alternatives = Array.isArray(options.alternatives) ? options.alternatives : [];
    this.state.format = format;
    this.state.provider = providerInfo;
    this.state.isSynced = typeof options.isSynced === 'boolean' ? options.isSynced : format !== 'txt';
    this.state.lyricsState = options.lyricsState || (trimmedText ? 'manual' : 'idle');
    this.notifyListeners();
  }

  /**
   * Set title and artist for resolution.
   * `channel` is the YouTube uploader and `durationSeconds` the video length:
   * both are sent as inference evidence only, never used as the artist.
   * Omit them to keep the current values.
   */
  setMetadata(title, artist, youtubeTitle = '', channel = undefined, durationSeconds = undefined) {
    this.state.title = title || '';
    this.state.artist = artist || '';
    this.state.youtubeTitle = youtubeTitle || '';
    if (channel !== undefined) {
      this.state.channel = channel || '';
    }
    if (durationSeconds !== undefined) {
      const seconds = Number(durationSeconds);
      this.state.durationSeconds = Number.isFinite(seconds) && seconds > 0 ? Math.round(seconds) : null;
    }
    this.notifyListeners();
  }

  /**
   * Request WhisperX word-level alignment for the current lyrics draft.
   */
  setAlignLyricsRequested(requested) {
    this.state.alignLyricsRequested = Boolean(requested);
    this.notifyListeners();
  }

  /**
   * Set optional per-submission WhisperX language override.
   */
  setWhisperxAlignLanguageOverride(value) {
    const normalized = String(value || '').trim().toLowerCase();
    this.state.whisperxAlignLanguageOverride =
      normalized === 'auto' || normalized === 'default' ? '' : normalized;
    this.notifyListeners();
  }

  /**
   * Set optional line-processing settings used before WhisperX alignment.
   */
  setLineProcessingSettings(enabled, maxLineLength = 36, maxLineLengthCjk = 12) {
    const parseLength = (value, fallback) => {
      if (String(value ?? '').trim() === '') {
        return fallback;
      }
      const parsed = Number(value);
      if (!Number.isFinite(parsed)) {
        return fallback;
      }
      return Math.trunc(parsed);
    };
    this.state.processLyricsLines = Boolean(enabled);
    if (this.state.processLyricsLines) {
      this.state.maxLineLength = parseLength(maxLineLength, this.state.maxLineLength ?? 36);
      this.state.maxLineLengthCjk = parseLength(maxLineLengthCjk, this.state.maxLineLengthCjk ?? 12);
    }
    this.notifyListeners();
  }

  /**
   * Get metadata for submission (used when adding to queue/saving)
   */
  getSubmissionMetadata(fallbackTitle = '', fallbackArtist = '') {
    return {
      title: (this.state.title || fallbackTitle || '').trim(),
      artist: (this.state.artist || fallbackArtist || '').trim(),
    };
  }

  /**
   * Check if lyrics should auto-resolve
   * (enabled, not already loading, no manual content, no completed lookup)
   */
  shouldAutoResolve() {
    if (!this.state.lyricsEnabled) return false;
    if (this.state.lyricsState === 'loading') return false;
    if (this.hasManualLyrics()) return false;
    const hasCompletedLookup = ['resolved', 'not_found', 'error', 'manual'].includes(this.state.lyricsState);
    return !hasCompletedLookup;
  }

  /**
   * Resolve lyrics via API call
   * Supports 'manual' trigger (user clicked search) or 'auto' trigger (modal opened)
   */
  async resolve(trigger = 'manual') {
    if (!this.state.lyricsEnabled) return;

    const title = (this.state.title || '').trim();
    if (!title) {
      this.state.lyricsState = 'error';
      this.notifyListeners();
      return;
    }

    this.cancelInFlight();
    const requestId = ++this.requestId;
    const abortController = new AbortController();
    this.abortController = abortController;
    
    this.state.lyricsState = 'loading';
    this.state.provider = '';
    this.state.isSynced = false;
    this.state.alternatives = [];
    this.notifyListeners();

    const payload = { title };
    if (this.state.artist) {
      payload.artist = this.state.artist;
    }
    if (trigger === 'auto' && this.state.youtubeTitle) {
      payload.youtube_title = this.state.youtubeTitle;
    }
    if (trigger === 'auto' && this.state.channel) {
      payload.channel = this.state.channel;
    }
    if (this.state.durationSeconds) {
      payload.duration = this.state.durationSeconds;
    }

    if (trigger == 'manual') {
      payload.infer = false;
    }

    try {
      const response = await fetch(`${this.apiBase}/api/lyrics/resolve`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        signal: abortController.signal,
      });

      if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        throw new Error(error.detail || LyricsManager.t('lyrics.search_failed'));
      }

      const result = await response.json();
      
      if (requestId !== this.requestId) return;

      this.state.lyricsState = result.status;
      this.state.provider = result.provider || '';
      this.state.isSynced = Boolean(result.is_synced);
      this.state.format = result.lyrics_format || (this.state.isSynced ? 'lrc' : 'txt');
      this.state.alternatives = Array.isArray(result.alternatives) ? result.alternatives : [];

      if (result.title) {
        this.state.title = result.title;
      }
      if (result.artist) {
        this.state.artist = result.artist;
      }
      if (result.status === 'resolved' && result.lyrics) {
        this.state.text = result.lyrics;
      }

      this.notifyListeners();
    } catch (error) {
      if (requestId !== this.requestId) return;
      if (error?.name === 'AbortError') return;
      
      this.state.lyricsState = 'error';
      this.state.provider = '';
      this.state.isSynced = false;
      this.notifyListeners();
      
      throw error;
    } finally {
      if (requestId === this.requestId) {
        this.abortController = null;
      }
    }
  }

  /**
   * Handle manual text change (user editing the textarea)
   */
  handleTextChange(newText) {
    if (!this.state.lyricsEnabled) return;
    
    this.cancelInFlight();
    const trimmedText = (newText || '').trim();
    this.state.text = trimmedText;
    this.state.alternatives = [];

    if (trimmedText) {
      this.state.lyricsState = 'manual';
      this.state.format = LyricsManager.inferFormat(trimmedText);
      this.state.isSynced = this.state.format !== 'txt';
      if (LyricsManager.isWordSyncedFormat(this.state.format)) {
        this.state.alignLyricsRequested = false;
        // WhisperX is skipped, but rewrapping lines from word timings stays on by default.
        this.state.processLyricsLines = true;
      }
    } else if (this.state.lyricsState === 'manual') {
      this.state.lyricsState = 'idle';
      this.state.format = 'txt';
      this.state.isSynced = false;
    }
    
    this.notifyListeners();
  }

  /**
   * Handle file upload (from file input)
   */
  async handleFileUpload(file) {
    if (!file) return;
    
    this.cancelInFlight();
    
    try {
      const text = await file.text();
      this.state.text = text.trim();
      this.state.alternatives = [];
      this.state.format = LyricsManager.inferFormatFromFilename(file.name);
      this.state.isSynced = this.state.format !== 'txt';
      this.state.provider = `upload:${file.name}`;
      this.state.lyricsState = 'manual';
      if (LyricsManager.isWordSyncedFormat(this.state.format)) {
        this.state.alignLyricsRequested = false;
        // WhisperX is skipped, but rewrapping lines from word timings stays on by default.
        this.state.processLyricsLines = true;
      }
      this.notifyListeners();
    } catch (error) {
      console.error('Failed to read lyrics file:', error);
      throw error;
    }
  }

  /** Select an alternate representation returned by a provider. */
  selectAlternative(format) {
    const alternative = this.state.alternatives.find((item) => item?.format === format);
    if (!alternative || !alternative.lyrics) return false;
    this.cancelInFlight();
    this.state.text = String(alternative.lyrics).trim();
    this.state.format = alternative.format;
    this.state.isSynced = Boolean(alternative.is_synced);
    this.state.provider = alternative.provider || this.state.provider;
    this.state.lyricsState = 'resolved';
    if (LyricsManager.isWordSyncedFormat(this.state.format)) {
      this.state.alignLyricsRequested = false;
      // WhisperX is skipped, but rewrapping lines from word timings stays on by default.
      this.state.processLyricsLines = true;
    } else if (this.state.format === 'lrc' && this.state.isSynced) {
      // Restoring the safe LRC representation should make WhisperX available again.
      this.state.alignLyricsRequested = true;
    }
    this.notifyListeners();
    return true;
  }

  /**
   * Build Google search URL for lyrics
   */
  buildGoogleSearchUrl() {
    const query = [
      this.state.title,
      this.state.artist,
      'lyrics'
    ].filter(Boolean).join(' ') || 'lyrics';
    return `https://www.google.com/search?q=${encodeURIComponent(query)}`;
  }

  /**
   * Get lyrics submission payload for queue/media operations
   */
  getLyricsSubmissionPayload() {
    if (!this.state.lyricsEnabled) {
      return null;
    }

    const lyricsText = this.getSubmissionText();
    if (!lyricsText) {
      return null;
    }

    const alignLyrics = Boolean(this.state.alignLyricsRequested);
    const payload = {
      lyrics_text: lyricsText,
      lyrics_format: this.state.format,
      align_lyrics: alignLyrics,
      process_lyrics_lines: Boolean(this.state.processLyricsLines),
    };
    if (alignLyrics && this.state.whisperxAlignLanguageOverride) {
      payload.whisperx_align_language_override = this.state.whisperxAlignLanguageOverride;
    }
    if (this.state.processLyricsLines) {
      payload.max_line_length = this.state.maxLineLength;
      payload.max_line_length_cjk = this.state.maxLineLengthCjk;
    }
    return payload;
  }

  /**
   * Utility: Get status label for UI display
   */
  static getStatusLabel(state) {
    const labels = {
      idle: LyricsManager.t('lyrics.idle'),
      loading: LyricsManager.t('lyrics.searching'),
      resolved: LyricsManager.t('lyrics.resolved'),
      not_found: LyricsManager.t('lyrics.not_found'),
      error: LyricsManager.t('lyrics.status_error'),
      manual: LyricsManager.t('lyrics.manual'),
    };
    return labels[state] || LyricsManager.t('common.unknown');
  }

  /**
   * Utility: Get status CSS class for UI display
   */
  static getStatusClassName(state) {
    const classes = {
      idle: 'bg-on-surface/5 text-on-surface-variant',
      loading: 'bg-primary/10 text-primary',
      resolved: 'bg-secondary/10 text-secondary',
      not_found: 'bg-error/10 text-error',
      error: 'bg-error/10 text-error',
      manual: 'bg-secondary/10 text-secondary',
    };
    return classes[state] || classes.idle;
  }

  /**
   * Utility: Get help text for given state
   */
  static getHelpText(state, isSynced = false) {
    const texts = {
      idle: LyricsManager.t('lyrics.help_default'),
      loading: LyricsManager.t('lyrics.help_loading'),
      not_found: LyricsManager.t('lyrics.help_not_found'),
      error: LyricsManager.t('lyrics.help_error'),
      resolved: isSynced
        ? LyricsManager.t('lyrics.help_resolved_timed')
        : LyricsManager.t('lyrics.help_resolved_plain'),
      manual: LyricsManager.t('lyrics.help_manual'),
    };
    return texts[state] || texts.idle;
  }

  static t(key, params = {}) {
    return window.KaraokeI18n?.t(key, params) || key;
  }
}
