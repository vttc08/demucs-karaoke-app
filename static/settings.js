const appUrl = window.KaraokeURLs?.appUrl || ((path) => path);
const t = window.KaraokeI18n?.t?.bind(window.KaraokeI18n) || ((key, params = {}) => key);
const SETTINGS_API = appUrl("/api/settings/");
const DEMUCS_HEALTH_API = appUrl("/api/settings/demucs-health");
const STORAGE_USAGE_API = appUrl("/api/settings/storage-usage");
const STORAGE_CLEANUP_API = appUrl("/api/settings/storage-cleanup");
const DEMUCS_GC_API = appUrl("/api/settings/demucs/gc");
const PROXY_INFO_API = appUrl("/api/settings/proxy-info");
const YTDLP_VERSION_API = appUrl("/api/settings/ytdlp/version");
const YTDLP_UPDATE_API = appUrl("/api/settings/ytdlp/update");
const YTDLP_NIGHTLY_UPDATE_API = appUrl("/api/settings/ytdlp/update-nightly");
const WHISPERX_PRELOAD_API = appUrl("/api/settings/whisperx/preload");
const LYRICS_PROVIDERS_API = appUrl("/api/lyrics/providers");
const form = document.getElementById("settings-form");
const saveBtn = document.getElementById("save-settings-btn");
const checkDemucsBtn = document.getElementById("check-demucs-btn");
const statusEl = document.getElementById("settings-status");
const saveFeedback = document.getElementById("save-feedback");
const saveFeedbackIcon = document.getElementById("save-feedback-icon");
const saveFeedbackText = document.getElementById("save-feedback-text");
const refreshYtdlpVersionBtn = document.getElementById("refresh-ytdlp-version-btn");
const updateYtdlpBtn = document.getElementById("update-ytdlp-btn");
const updateYtdlpNightlyBtn = document.getElementById("update-ytdlp-nightly-btn");
const preloadWhisperxBtn = document.getElementById("preload-whisperx-btn");
const proxyInfoBtn = document.getElementById("check-proxy-info-btn");
const ytdlpVersionText = document.getElementById("ytdlp-version-text");
const ytdlpUpdateStatus = document.getElementById("ytdlp-update-status");
const whisperxPreloadStatus = document.getElementById("whisperx-preload-status");
const proxyInfoStatus = document.getElementById("proxy-info-status");
const proxyInfoIpText = document.getElementById("proxy-info-ip-text");
const proxyInfoOrgText = document.getElementById("proxy-info-org-text");
const proxyInfoLocationText = document.getElementById("proxy-info-location-text");
const checkStorageUsageBtn = document.getElementById("check-storage-usage-btn");
const storageUsageStatus = document.getElementById("storage-usage-status");
const storageUsageMediaText = document.getElementById("storage-usage-media-text");
const storageUsageCacheText = document.getElementById("storage-usage-cache-text");
const storageUsageDatabaseText = document.getElementById("storage-usage-database-text");
const storageUsageDatabaseNote = document.getElementById("storage-usage-database-note");
const storageUsageTotalText = document.getElementById("storage-usage-total-text");
const storageCleanupBtn = document.getElementById("cleanup-storage-btn");
const storageCleanupStatus = document.getElementById("storage-cleanup-status");
const whisperxAlignLanguageGroup = document.getElementById("whisperx-align-language-group");
const engineStatusDot = document.getElementById("engine-status-dot");
const engineStatusText = document.getElementById("engine-status-text");
const lastSyncText = document.getElementById("last-sync-text");
const demucsGcBtn = document.getElementById("demucs-gc-btn");
const demucsGcStatus = document.getElementById("demucs-gc-status");
const demucsMp3BitrateGroup = document.getElementById("demucs-mp3-bitrate-group");
const demucsModelGroup = document.getElementById("demucs-model-group");
const sherpaSpleeterModelGroup = document.getElementById("sherpa-spleeter-model-group");
const ENGINE_STATUS_STORAGE_KEY = "karaoke.engineStatus";
let saveFeedbackTimer = null;
let savedFormSnapshot = null;
let formBusy = false;

const fields = {
    demucs_api_url: document.getElementById("demucs_api_url"),
    demucs_api_key: document.getElementById("demucs_api_key"),
    demucs_model: document.getElementById("demucs_model"),
    separation_backend: document.getElementById("separation_backend"),
    sherpa_spleeter_model: document.getElementById("sherpa_spleeter_model"),
    demucs_device: document.getElementById("demucs_device"),
    demucs_output_format: document.getElementById("demucs_output_format"),
    demucs_mp3_bitrate: document.getElementById("demucs_mp3_bitrate"),
    demucs_direct_media_max_mb: document.getElementById("demucs_direct_media_max_mb"),
    demucs_poll_interval_seconds: document.getElementById("demucs_poll_interval_seconds"),
    whisperx_transcription_model: document.getElementById("whisperx_transcription_model"),
    whisperx_align_language: document.getElementById("whisperx_align_language"),
    whisperx_detect_language: document.getElementById("whisperx_detect_language"),
    whisperx_use_synced_lyrics: document.getElementById("whisperx_use_synced_lyrics"),
    whisperx_preload_models: document.getElementById("whisperx_preload_models"),
    media_path: document.getElementById("media_path"),
    cache_path: document.getElementById("cache_path"),
    ytdlp_path: document.getElementById("ytdlp_path"),
    ytdlp_deno_path: document.getElementById("ytdlp_deno_path"),
    ytdlp_proxy_url: document.getElementById("ytdlp_proxy_url"),
    ytdlp_video_resolution: document.getElementById("ytdlp_video_resolution"),
    ytdlp_video_codec: document.getElementById("ytdlp_video_codec"),
    concurrent_ytdlp_search_enabled: document.getElementById("concurrent_ytdlp_search_enabled"),
    ffmpeg_path: document.getElementById("ffmpeg_path"),
    ffmpeg_audio_codec: document.getElementById("ffmpeg_audio_codec"),
    stage_qr_url: document.getElementById("stage_qr_url"),
    stage_lobby_media_path: document.getElementById("stage_lobby_media_path"),
    stage_vocals_volume_default: document.getElementById("stage_vocals_volume_default"),
};

const lyricsProvidersList = document.getElementById("lyrics-providers-list");
const lyricsProvidersStatus = document.getElementById("lyrics-providers-status");
const lyricsProviderPrimarySelect = document.getElementById("lyrics_provider_primary");
// Effective provider order from the server: [{name, kind, enabled, configured, primary, cooldown_seconds}].
// The default provider keeps its slot in this array so the saved order round-trips unchanged.
let lyricsProviders = [];
// Saved default choice; the server falls back to Musixmatch, then none, when it is inactive.
let lyricsProviderPrimary = "musixmatch";

function getLyricsProviderPayload() {
    if (!lyricsProviders.length) {
        return {};
    }
    return {
        lyrics_provider_order: lyricsProviders.map((provider) => ({name: provider.name, enabled: provider.enabled})),
        lyrics_provider_primary: lyricsProviderPrimary,
    };
}

function getBackupLyricsProviders() {
    return lyricsProviders.filter((provider) => provider.name !== lyricsProviderPrimary);
}

function setLyricsProvidersStatus(message) {
    if (!lyricsProvidersStatus) {
        return;
    }
    lyricsProvidersStatus.textContent = message || "";
    lyricsProvidersStatus.classList.toggle("hidden", !message);
}

function moveBackupLyricsProvider(backupIndex, delta) {
    // Swap with the neighbouring backup provider; the default's slot is untouched.
    const backups = getBackupLyricsProviders();
    const neighbour = backups[backupIndex + delta];
    if (!neighbour) {
        return;
    }
    const from = lyricsProviders.indexOf(backups[backupIndex]);
    const to = lyricsProviders.indexOf(neighbour);
    [lyricsProviders[from], lyricsProviders[to]] = [lyricsProviders[to], lyricsProviders[from]];
    renderBackupLyricsProviders();
    syncDirtyState();
}

function buildProviderIconButton(icon, label, disabled, onClick) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-white/10 text-on-surface-variant transition hover:border-primary/30 hover:text-primary disabled:opacity-30";
    button.setAttribute("aria-label", label);
    button.title = label;
    button.disabled = disabled;
    const iconEl = document.createElement("span");
    iconEl.className = "material-symbols-outlined text-sm";
    iconEl.textContent = icon;
    button.appendChild(iconEl);
    button.addEventListener("click", onClick);
    return button;
}

function buildProviderBadge(text, tone) {
    const badge = document.createElement("span");
    badge.className = `rounded-full px-1.5 py-px text-[10px] font-bold uppercase tracking-wider ${tone}`;
    badge.textContent = text;
    return badge;
}

function getLyricsProviderNotes(provider) {
    const notes = [];
    if (provider.kind === "custom") {
        notes.push({text: t("settings.lyrics_provider_custom"), tone: "bg-secondary/15 text-secondary"});
    }
    if (!provider.configured) {
        notes.push({text: t("settings.lyrics_provider_not_configured"), tone: "bg-error/15 text-error"});
    }
    if (Number(provider.cooldown_seconds) > 0) {
        notes.push({
            text: t("settings.lyrics_provider_cooldown", {seconds: Math.ceil(Number(provider.cooldown_seconds))}),
            tone: "bg-tertiary/15 text-tertiary",
        });
    }
    return notes;
}

function renderLyricsProviderPrimarySelect() {
    if (!lyricsProviderPrimarySelect) {
        return;
    }
    lyricsProviderPrimarySelect.replaceChildren();
    const names = lyricsProviders.map((provider) => provider.name);
    // Keep a saved default that is not installed right now, so saving does not silently change it.
    if (names.length && lyricsProviderPrimary && !names.includes(lyricsProviderPrimary)) {
        names.unshift(lyricsProviderPrimary);
    }
    names.forEach((name) => {
        const provider = lyricsProviders.find((item) => item.name === name);
        const notes = provider ? getLyricsProviderNotes(provider).map((note) => note.text) : [];
        const option = document.createElement("option");
        option.value = name;
        option.textContent = notes.length ? `${name} (${notes.join(", ")})` : name;
        lyricsProviderPrimarySelect.appendChild(option);
    });
    lyricsProviderPrimarySelect.value = lyricsProviderPrimary;
    lyricsProviderPrimarySelect.disabled = !names.length;
}

function renderBackupLyricsProviders() {
    if (!lyricsProvidersList) {
        return;
    }
    lyricsProvidersList.replaceChildren();
    const backups = getBackupLyricsProviders();
    if (!backups.length) {
        setLyricsProvidersStatus(t("settings.lyrics_providers_empty"));
        return;
    }
    setLyricsProvidersStatus("");
    backups.forEach((provider, index) => {
        const row = document.createElement("li");
        row.className = "flex items-center gap-2 rounded-lg bg-surface-container py-1.5 pl-3 pr-1.5";
        row.dataset.providerName = provider.name;

        // Checkbox + name share one label so tapping the name toggles the provider.
        const label = document.createElement("label");
        label.className = "flex min-w-0 flex-1 cursor-pointer items-center gap-3";
        const enabledInput = document.createElement("input");
        enabledInput.type = "checkbox";
        enabledInput.className = "h-5 w-5 shrink-0 accent-primary";
        enabledInput.checked = Boolean(provider.enabled);
        enabledInput.addEventListener("change", () => {
            provider.enabled = enabledInput.checked;
        });

        const text = document.createElement("span");
        text.className = "flex min-w-0 flex-col";
        const name = document.createElement("span");
        name.className = "break-all text-sm font-semibold leading-tight text-on-surface";
        name.textContent = provider.name;
        text.appendChild(name);
        const notes = getLyricsProviderNotes(provider);
        if (notes.length) {
            const badges = document.createElement("span");
            badges.className = "mt-1 flex flex-wrap gap-1";
            notes.forEach((note) => badges.appendChild(buildProviderBadge(note.text, note.tone)));
            text.appendChild(badges);
        }
        label.append(enabledInput, text);

        const moves = document.createElement("div");
        moves.className = "flex shrink-0 items-center gap-1";
        moves.append(
            buildProviderIconButton(
                "arrow_upward",
                t("settings.lyrics_provider_move_up_named", {name: provider.name}),
                index === 0,
                () => moveBackupLyricsProvider(index, -1),
            ),
            buildProviderIconButton(
                "arrow_downward",
                t("settings.lyrics_provider_move_down_named", {name: provider.name}),
                index === backups.length - 1,
                () => moveBackupLyricsProvider(index, 1),
            ),
        );

        row.append(label, moves);
        lyricsProvidersList.appendChild(row);
    });
}

function renderLyricsProviders() {
    renderLyricsProviderPrimarySelect();
    renderBackupLyricsProviders();
}

if (lyricsProviderPrimarySelect) {
    lyricsProviderPrimarySelect.addEventListener("change", () => {
        lyricsProviderPrimary = lyricsProviderPrimarySelect.value;
        // The default must be on; the server ignores a disabled default.
        const chosen = lyricsProviders.find((provider) => provider.name === lyricsProviderPrimary);
        if (chosen) {
            chosen.enabled = true;
        }
        renderBackupLyricsProviders();
    });
}

async function loadLyricsProviders() {
    if (!lyricsProvidersList) {
        return;
    }
    try {
        const response = await fetch(LYRICS_PROVIDERS_API);
        if (!response.ok) {
            throw new Error(t("settings.lyrics_providers_load_failed"));
        }
        const rows = await response.json();
        lyricsProviders = Array.isArray(rows) ? rows.map((row) => ({...row})) : [];
        renderLyricsProviders();
    } catch (error) {
        lyricsProviders = [];
        renderLyricsProviderPrimarySelect();
        lyricsProvidersList.replaceChildren();
        setLyricsProvidersStatus(String(error.message || t("settings.lyrics_providers_load_failed")));
    }
}

function setStatus(message, isError = false) {
    if (statusEl) {
        statusEl.textContent = message;
        statusEl.classList.toggle("text-error", isError);
        statusEl.classList.toggle("text-secondary", !isError);
    }
}

function setDirtyState(isDirty) {
    if (!saveBtn) {
        return;
    }

    saveBtn.hidden = !isDirty;
    saveBtn.setAttribute("aria-hidden", isDirty ? "false" : "true");
    saveBtn.disabled = formBusy || !isDirty;
    if (isDirty && !formBusy) {
        setStatus(t("settings.unsaved_changes"));
    }
}

function syncDirtyState() {
    if (savedFormSnapshot === null) {
        setDirtyState(false);
        return;
    }
    setDirtyState(getFormSnapshot() !== savedFormSnapshot);
}

function showSaveFeedback(message, isError = false) {
    if (!saveFeedback || !saveFeedbackText || !saveFeedbackIcon) {
        return;
    }

    if (saveFeedbackTimer) {
        clearTimeout(saveFeedbackTimer);
        saveFeedbackTimer = null;
    }

    saveFeedbackText.textContent = message;
    saveFeedbackIcon.textContent = isError ? "error" : "check_circle";
    saveFeedbackIcon.classList.toggle("text-error", isError);
    saveFeedbackIcon.classList.toggle("text-primary", !isError);
    saveFeedback.classList.toggle("border-error/40", isError);
    saveFeedback.classList.toggle("border-primary/30", !isError);

    saveFeedback.classList.remove("opacity-0", "-translate-y-3");
    saveFeedback.classList.add("opacity-100", "translate-y-0");

    saveFeedbackTimer = setTimeout(() => {
        saveFeedback.classList.remove("opacity-100", "translate-y-0");
        saveFeedback.classList.add("opacity-0", "-translate-y-3");
    }, 2800);
}

function formatBytes(bytes) {
    const value = Number(bytes);
    if (!Number.isFinite(value) || value < 0) {
        return "0 B";
    }
    const units = ["B", "KiB", "MiB", "GiB", "TiB"];
    let amount = value;
    let unitIndex = 0;
    while (amount >= 1024 && unitIndex < units.length - 1) {
        amount /= 1024;
        unitIndex += 1;
    }
    return unitIndex === 0 ? `${Math.round(amount)} ${units[unitIndex]}` : `${amount.toFixed(1)} ${units[unitIndex]}`;
}

function persistEngineStatus(state, detail) {
    try {
        localStorage.setItem(
            ENGINE_STATUS_STORAGE_KEY,
            JSON.stringify({state, detail}),
        );
    } catch (_) {
        // Keep UX functional even when storage is unavailable.
    }
}

function readPersistedEngineStatus() {
    try {
        const raw = localStorage.getItem(ENGINE_STATUS_STORAGE_KEY);
        return raw ? JSON.parse(raw) : null;
    } catch (_) {
        return null;
    }
}

function setEngineStatus(state, detail, persist = true) {
    if (!engineStatusText || !lastSyncText || !engineStatusDot) {
        return;
    }

    if (state === "online") {
        engineStatusText.textContent = t("settings.engine_online");
    } else if (state === "offline") {
        engineStatusText.textContent = t("settings.engine_offline");
    } else if (state === "checking") {
        engineStatusText.textContent = t("settings.engine_checking");
    } else {
        engineStatusText.textContent = t("settings.engine_unknown");
    }

    engineStatusDot.classList.remove("bg-primary", "bg-error", "bg-warning", "bg-outline");
    if (state === "online") {
        engineStatusDot.classList.add("bg-primary");
    } else if (state === "offline") {
        engineStatusDot.classList.add("bg-error");
    } else if (state === "checking") {
        engineStatusDot.classList.add("bg-warning");
    } else {
        engineStatusDot.classList.add("bg-outline");
    }

    lastSyncText.textContent = detail;
    if (persist && (state === "online" || state === "offline" || state === "unknown")) {
        persistEngineStatus(state, detail);
    }
}

function applyDemucsHealthToUI(health, persist = true) {
    const detail = health.detail || (health.healthy ? t("settings.healthy") : t("settings.unavailable"));
    setEngineStatus(health.healthy ? "online" : "offline", detail, persist);
}

function setFormState(disabled) {
    formBusy = disabled;
    if (saveBtn) {
        saveBtn.disabled = disabled || savedFormSnapshot === null || getFormSnapshot() === savedFormSnapshot;
    }
    if (checkDemucsBtn) {
        checkDemucsBtn.disabled = disabled;
    }
    if (preloadWhisperxBtn) {
        preloadWhisperxBtn.disabled = disabled;
    }
    if (proxyInfoBtn) {
        proxyInfoBtn.disabled = disabled;
    }
    if (checkStorageUsageBtn) {
        checkStorageUsageBtn.disabled = disabled;
    }
    if (storageCleanupBtn) {
        storageCleanupBtn.disabled = disabled;
    }
    if (demucsGcBtn) {
        demucsGcBtn.disabled = disabled;
    }
    Object.values(fields).forEach((field) => {
        field.disabled = disabled;
    });
}

function setYtdlpActionsState(disabled) {
    if (refreshYtdlpVersionBtn) {
        refreshYtdlpVersionBtn.disabled = disabled;
    }
    if (updateYtdlpBtn) {
        updateYtdlpBtn.disabled = disabled;
    }
    if (updateYtdlpNightlyBtn) {
        updateYtdlpNightlyBtn.disabled = disabled;
    }
}

function setWhisperxPreloadState(disabled) {
    if (preloadWhisperxBtn) {
        preloadWhisperxBtn.disabled = disabled;
    }
}

function setYtdlpStatus(message, isError = false) {
    if (!ytdlpUpdateStatus) {
        return;
    }
    ytdlpUpdateStatus.textContent = message;
    ytdlpUpdateStatus.classList.toggle("text-error", isError);
    ytdlpUpdateStatus.classList.toggle("text-on-surface-variant", !isError);
}

function setWhisperxPreloadStatus(message, isError = false) {
    if (!whisperxPreloadStatus) {
        return;
    }
    whisperxPreloadStatus.textContent = message;
    whisperxPreloadStatus.classList.toggle("text-error", isError);
    whisperxPreloadStatus.classList.toggle("text-on-surface-variant", !isError);
}

function setProxyInfoStatus(message, isError = false) {
    if (!proxyInfoStatus) {
        return;
    }
    proxyInfoStatus.textContent = message;
    proxyInfoStatus.classList.toggle("text-error", isError);
    proxyInfoStatus.classList.toggle("text-on-surface-variant", !isError);
}

function setStorageUsageStatus(message, isError = false) {
    if (!storageUsageStatus) {
        return;
    }
    storageUsageStatus.textContent = message;
    storageUsageStatus.classList.toggle("text-error", isError);
    storageUsageStatus.classList.toggle("text-on-surface-variant", !isError);
}

function setStorageCleanupStatus(message, isError = false) {
    if (!storageCleanupStatus) {
        return;
    }
    storageCleanupStatus.textContent = message;
    storageCleanupStatus.classList.toggle("text-error", isError);
    storageCleanupStatus.classList.toggle("text-on-surface-variant", !isError);
}

function setDemucsGcStatus(message, isError = false) {
    if (!demucsGcStatus) {
        return;
    }
    demucsGcStatus.textContent = message;
    demucsGcStatus.classList.toggle("text-error", isError);
    demucsGcStatus.classList.toggle("text-on-surface-variant", !isError);
}

function setProxyInfoValues(data) {
    if (proxyInfoIpText) {
        proxyInfoIpText.textContent = data?.ip || t("common.unknown");
    }
    if (proxyInfoOrgText) {
        proxyInfoOrgText.textContent = data?.org || t("common.unknown");
    }
    if (proxyInfoLocationText) {
        const city = data?.city || "";
        const country = data?.country || "";
        proxyInfoLocationText.textContent = city && country
            ? `${city}, ${country}`
            : city || country || t("common.unknown");
    }
}

function resetProxyInfoDisplay() {
    setProxyInfoValues({});
    setProxyInfoStatus(t("settings.proxy_info_idle"));
}

function setStorageUsageValues(data) {
    if (storageUsageMediaText) {
        storageUsageMediaText.textContent = data?.media_display || t("common.unknown");
    }
    if (storageUsageCacheText) {
        storageUsageCacheText.textContent = data?.cache_display || t("common.unknown");
    }
    if (storageUsageDatabaseText) {
        storageUsageDatabaseText.textContent = data?.database_available
            ? (data.database_display || t("common.unknown"))
            : t("common.na");
    }
    if (storageUsageDatabaseNote) {
        storageUsageDatabaseNote.textContent = data?.database_available
            ? ""
            : t("settings.storage_usage_database_note");
        storageUsageDatabaseNote.classList.toggle("hidden", Boolean(data?.database_available));
    }
    if (storageUsageTotalText) {
        storageUsageTotalText.textContent = data?.total_display || t("common.unknown");
    }
}

function getFormPayload() {
    const payload = {
        demucs_api_url: fields.demucs_api_url.value.trim(),
        demucs_api_key: fields.demucs_api_key.value.trim(),
        demucs_model: fields.demucs_model.value,
        separation_backend: fields.separation_backend.value,
        sherpa_spleeter_model: fields.sherpa_spleeter_model.value,
        demucs_device: fields.demucs_device.value,
        demucs_output_format: fields.demucs_output_format.value,
        demucs_mp3_bitrate: Number(fields.demucs_mp3_bitrate.value),
        demucs_direct_media_max_mb: Number(fields.demucs_direct_media_max_mb.value),
        demucs_poll_interval_seconds: Number(fields.demucs_poll_interval_seconds.value),
        whisperx_transcription_model: fields.whisperx_transcription_model.value.trim(),
        whisperx_align_language: fields.whisperx_align_language.value.trim(),
        whisperx_detect_language: fields.whisperx_detect_language.checked,
        whisperx_use_synced_lyrics: fields.whisperx_use_synced_lyrics.checked,
        whisperx_preload_models: fields.whisperx_preload_models.value.trim(),
        media_path: fields.media_path.value.trim(),
        cache_path: fields.cache_path.value.trim(),
        ytdlp_path: fields.ytdlp_path.value.trim(),
        ytdlp_deno_path: fields.ytdlp_deno_path.value.trim(),
        ytdlp_proxy_url: fields.ytdlp_proxy_url.value.trim(),
        ytdlp_video_resolution: fields.ytdlp_video_resolution.value,
        ytdlp_video_codec: fields.ytdlp_video_codec.value.trim(),
        concurrent_ytdlp_search_enabled: fields.concurrent_ytdlp_search_enabled.checked,
        ...getLyricsProviderPayload(),
        ffmpeg_path: fields.ffmpeg_path.value.trim(),
        ffmpeg_audio_codec: fields.ffmpeg_audio_codec.value.trim(),
        stage_qr_url: fields.stage_qr_url ? fields.stage_qr_url.value.trim() : "",
        stage_lobby_media_path: fields.stage_lobby_media_path ? fields.stage_lobby_media_path.value.trim() : "",
        stage_vocals_volume_default: fields.stage_vocals_volume_default
            ? Number(fields.stage_vocals_volume_default.value) / 100
            : 1.0,
    };
    return payload;
}

function getFormSnapshot() {
    return JSON.stringify(getFormPayload());
}

function saveCurrentFormSnapshot() {
    savedFormSnapshot = getFormSnapshot();
    setDirtyState(false);
}

function setWhisperxAlignLanguageState(disabled) {
    const field = fields.whisperx_align_language;
    if (!field) {
        return;
    }

    field.disabled = disabled;
    if (whisperxAlignLanguageGroup) {
        whisperxAlignLanguageGroup.classList.toggle("opacity-60", disabled);
    }
}

function updateWhisperxLanguageUi() {
    setWhisperxAlignLanguageState(Boolean(fields.whisperx_detect_language?.checked));
}

async function checkYtdlpVersion() {
    if (!ytdlpVersionText) {
        return;
    }
    setYtdlpActionsState(true);
    setYtdlpStatus(t("settings.checking_ytdlp"));
    try {
        const response = await fetch(YTDLP_VERSION_API);
        if (!response.ok) {
            const errorPayload = await response.json();
            throw new Error(errorPayload.detail || t("settings.check_ytdlp_failed"));
        }
        const data = await response.json();
        ytdlpVersionText.textContent = data.version;
        setYtdlpStatus(t("settings.current_version", { version: data.version }));
    } catch (error) {
        setYtdlpStatus(String(error.message || t("settings.check_ytdlp_failed")), true);
    } finally {
        setYtdlpActionsState(false);
    }
}

async function updateYtdlp(channel = "stable") {
    if (!ytdlpVersionText) {
        return;
    }
    const isNightly = channel === "nightly";
    const updateApi = isNightly ? YTDLP_NIGHTLY_UPDATE_API : YTDLP_UPDATE_API;
    setYtdlpActionsState(true);
    setYtdlpStatus(t(isNightly ? "settings.updating_ytdlp_nightly" : "settings.updating_ytdlp"));
    try {
        const response = await fetch(updateApi, {method: "POST"});
        if (!response.ok) {
            const errorPayload = await response.json();
            throw new Error(errorPayload.detail || t(isNightly ? "settings.update_ytdlp_nightly_failed" : "settings.update_ytdlp_failed"));
        }
        const data = await response.json();
        ytdlpVersionText.textContent = data.after_version;
        if (data.updated) {
            setYtdlpStatus(t(isNightly ? "settings.updated_ytdlp_nightly" : "settings.updated_ytdlp", { before: data.before_version, after: data.after_version }));
            showSaveFeedback(t(isNightly ? "settings.updated_ytdlp_nightly_success" : "settings.updated_ytdlp_success"), false);
        } else {
            setYtdlpStatus(t("settings.already_current_version", { version: data.after_version }));
            showSaveFeedback(t(isNightly ? "settings.ytdlp_nightly_already_current" : "settings.ytdlp_already_current"), false);
        }
    } catch (error) {
        const fallbackMessage = t(isNightly ? "settings.update_ytdlp_nightly_failed" : "settings.update_ytdlp_failed");
        setYtdlpStatus(String(error.message || fallbackMessage), true);
        showSaveFeedback(String(error.message || fallbackMessage), true);
    } finally {
        setYtdlpActionsState(false);
    }
}

async function preloadWhisperxModels() {
    if (!fields.whisperx_preload_models) {
        return;
    }

    setWhisperxPreloadState(true);
    setWhisperxPreloadStatus(t("settings.preloading_whisperx_models"));
    try {
        const response = await fetch(WHISPERX_PRELOAD_API, {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({
                whisperx_preload_models: fields.whisperx_preload_models.value.trim(),
            }),
        });
        if (!response.ok) {
            const errorPayload = await response.json();
            throw new Error(errorPayload.detail || t("settings.preload_whisperx_models_failed"));
        }
        const data = await response.json();
        const loadedCount = Array.isArray(data.loaded_entries) ? data.loaded_entries.length : 0;
        setWhisperxPreloadStatus(
            t("settings.preloaded_whisperx_models", {
                count: loadedCount,
                detail: data.detail || t("settings.preloaded_whisperx_models_default_detail"),
            }),
        );
        showSaveFeedback(
            t("settings.preloaded_whisperx_models_feedback", { count: loadedCount }),
            false,
        );
    } catch (error) {
        const message = String(error.message || t("settings.preload_whisperx_models_failed"));
        setWhisperxPreloadStatus(message, true);
        showSaveFeedback(message, true);
    } finally {
        setWhisperxPreloadState(false);
    }
}

async function triggerDemucsGarbageCollection() {
    if (!demucsGcBtn) {
        return;
    }

    demucsGcBtn.disabled = true;
    setDemucsGcStatus(t("settings.demucs_gc_running"));
    try {
        const response = await fetch(DEMUCS_GC_API, {
            method: "POST",
        });
        if (!response.ok) {
            const errorPayload = await response.json();
            throw new Error(errorPayload.detail || t("settings.demucs_gc_failed"));
        }
        const data = await response.json();
        setDemucsGcStatus(
            t("settings.demucs_gc_done", {
                mode: data.executed_mode || t("settings.demucs_gc_mode_unknown"),
                detail: data.detail || t("settings.demucs_gc_done_default"),
            }),
        );
        showSaveFeedback(
            t("settings.demucs_gc_feedback", {
                mode: data.executed_mode || t("settings.demucs_gc_mode_unknown"),
            }),
            false,
        );
    } catch (error) {
        const message = String(error.message || t("settings.demucs_gc_failed"));
        setDemucsGcStatus(message, true);
        showSaveFeedback(message, true);
    } finally {
        demucsGcBtn.disabled = false;
    }
}

async function checkProxyInfo() {
    if (!proxyInfoBtn || !fields.ytdlp_proxy_url) {
        return;
    }

    const proxyUrl = fields.ytdlp_proxy_url.value.trim();
    if (!proxyUrl) {
        setProxyInfoStatus(t("settings.proxy_info_requires_proxy"), true);
        return;
    }

    proxyInfoBtn.disabled = true;
    setProxyInfoStatus(t("settings.proxy_info_loading"));
    try {
        const response = await fetch(PROXY_INFO_API, {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({proxy_url: proxyUrl}),
        });
        if (!response.ok) {
            const errorPayload = await response.json();
            throw new Error(errorPayload.detail || t("settings.proxy_info_failed"));
        }
        const data = await response.json();
        setProxyInfoValues(data);
        setProxyInfoStatus(data.detail || t("settings.proxy_info_loaded"));
    } catch (error) {
        setProxyInfoStatus(String(error.message || t("settings.proxy_info_failed")), true);
    } finally {
        proxyInfoBtn.disabled = false;
    }
}

async function checkStorageUsage() {
    if (!checkStorageUsageBtn) {
        return;
    }

    checkStorageUsageBtn.disabled = true;
    setStorageUsageStatus(t("settings.storage_usage_loading"));
    try {
        const response = await fetch(STORAGE_USAGE_API);
        if (!response.ok) {
            const errorPayload = await response.json();
            throw new Error(errorPayload.detail || t("settings.storage_usage_failed"));
        }
        const data = await response.json();
        setStorageUsageValues(data);
        setStorageUsageStatus(t("settings.storage_usage_loaded"));
    } catch (error) {
        setStorageUsageStatus(String(error.message || t("settings.storage_usage_failed")), true);
    } finally {
        checkStorageUsageBtn.disabled = false;
    }
}

async function cleanupStorage() {
    if (!storageCleanupBtn) {
        return;
    }

    storageCleanupBtn.disabled = true;
    setStorageCleanupStatus(t("settings.storage_cleanup_running"));
    try {
        const response = await fetch(STORAGE_CLEANUP_API, {
            method: "POST",
        });
        if (!response.ok) {
            const errorPayload = await response.json();
            throw new Error(errorPayload.detail || t("settings.storage_cleanup_failed"));
        }
        const data = await response.json();
        setStorageCleanupStatus(
            t("settings.storage_cleanup_done", {
                cache_files: data.cache_deleted_files ?? 0,
                cache_bytes: formatBytes(data.cache_deleted_bytes ?? 0),
                tasks: data.db_deleted_done_tasks ?? 0,
                missing_media: data.db_deleted_missing_media_items ?? 0,
            }),
        );
        showSaveFeedback(
            t("settings.storage_cleanup_feedback", {
                cache_files: data.cache_deleted_files ?? 0,
                missing_media: data.db_deleted_missing_media_items ?? 0,
            }),
            false,
        );
        await checkStorageUsage();
    } catch (error) {
        setStorageCleanupStatus(String(error.message || t("settings.storage_cleanup_failed")), true);
        showSaveFeedback(String(error.message || t("settings.storage_cleanup_failed")), true);
    } finally {
        storageCleanupBtn.disabled = false;
    }
}

function applySettingsToForm(data) {
    fields.demucs_api_url.value = data.demucs_api_url || "";
    fields.demucs_api_key.value = data.demucs_api_key || "";
    fields.demucs_model.value = data.demucs_model || "htdemucs";
    fields.separation_backend.value = data.separation_backend || "demucs";
    fields.sherpa_spleeter_model.value = data.sherpa_spleeter_model || "fp16";
    fields.demucs_device.value = data.demucs_device || "cuda";
    fields.demucs_output_format.value = data.demucs_output_format || "wav";
    fields.demucs_mp3_bitrate.value = String(data.demucs_mp3_bitrate ?? 320);
    fields.demucs_direct_media_max_mb.value = String(data.demucs_direct_media_max_mb ?? 500);
    fields.demucs_poll_interval_seconds.value = String(data.demucs_poll_interval_seconds ?? 1.0);
    fields.whisperx_transcription_model.value = data.whisperx_transcription_model || "tiny";
    fields.whisperx_align_language.value = data.whisperx_align_language || "en";
    fields.whisperx_detect_language.checked = Boolean(data.whisperx_detect_language);
    fields.whisperx_use_synced_lyrics.checked = Boolean(data.whisperx_use_synced_lyrics);
    fields.whisperx_preload_models.value = data.whisperx_preload_models || "transcription=tiny,align=en";
    fields.media_path.value = data.media_path || "";
    fields.cache_path.value = data.cache_path || "";
    fields.ytdlp_path.value = data.ytdlp_path || "";
    fields.ytdlp_deno_path.value = data.ytdlp_deno_path || "";
    fields.ytdlp_proxy_url.value = data.ytdlp_proxy_url || "";
    fields.ytdlp_video_resolution.value = data.ytdlp_video_resolution || "default";
    fields.ytdlp_video_codec.value = data.ytdlp_video_codec || "";
    fields.concurrent_ytdlp_search_enabled.checked = Boolean(data.concurrent_ytdlp_search_enabled);
    lyricsProviderPrimary = data.lyrics_provider_primary || "musixmatch";
    fields.ffmpeg_path.value = data.ffmpeg_path || "";
    fields.ffmpeg_audio_codec.value = data.ffmpeg_audio_codec || "";
    if (fields.stage_qr_url) {
        fields.stage_qr_url.value = data.stage_qr_url || "";
    }
    if (fields.stage_lobby_media_path) {
        fields.stage_lobby_media_path.value = data.stage_lobby_media_path || "";
    }
    if (fields.stage_vocals_volume_default) {
        const defaultVolume = Number(data.stage_vocals_volume_default);
        const normalizedVolume = Number.isFinite(defaultVolume) ? Math.max(0, Math.min(1, defaultVolume)) : 1.0;
        fields.stage_vocals_volume_default.value = String(Math.round(normalizedVolume * 100));
    }
    updateWhisperxLanguageUi();
    updateSeparationBackendUi();
    updateDemucsOutputUi();
    resetProxyInfoDisplay();
}

function updateDemucsOutputUi() {
    const isMp3 = fields.demucs_output_format.value === "mp3";
    if (demucsMp3BitrateGroup) {
        demucsMp3BitrateGroup.classList.toggle("opacity-60", !isMp3);
    }
    fields.demucs_mp3_bitrate.disabled = !isMp3;
    fields.demucs_mp3_bitrate.required = isMp3;
}

function updateSeparationBackendUi() {
    const useSherpa = fields.separation_backend.value === "sherpa_spleeter";
    demucsModelGroup.classList.toggle("hidden", useSherpa);
    sherpaSpleeterModelGroup.classList.toggle("hidden", !useSherpa);
    sherpaSpleeterModelGroup.classList.toggle("flex", useSherpa);
}

async function loadSettings() {
    setFormState(true);
    setStatus(t("settings.loading"));
    try {
        const response = await fetch(SETTINGS_API);
        if (!response.ok) {
            throw new Error(t("settings.load_failed"));
        }
        const data = await response.json();
        applySettingsToForm(data);
        await loadLyricsProviders();
        saveCurrentFormSnapshot();
        setStatus(t("settings.loaded"));
        return true;
    } catch (error) {
        const message = String(error.message || t("settings.load_unable"));
        setStatus(message, true);
        showSaveFeedback(message, true);
        return false;
    } finally {
        setFormState(false);
    }
}

async function saveSettings() {
    if (!form.reportValidity()) {
        return false;
    }

    setFormState(true);
    setStatus(t("settings.saving"));
    showSaveFeedback(t("settings.saving"), false);
    const payload = getFormPayload();

    try {
        const response = await fetch(SETTINGS_API, {
            method: "PATCH",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(payload),
        });
        if (!response.ok) {
            const errorPayload = await response.json();
            throw new Error(errorPayload.detail || t("settings.save_failed"));
        }
        const updated = await response.json();
        applySettingsToForm(updated);
        await loadLyricsProviders();
        saveCurrentFormSnapshot();
        setEngineStatus("unknown", t("settings.check_demucs_hint"), false);
        setStatus(t("settings.saved"));
        showSaveFeedback(t("settings.saved_success"), false);
        return true;
    } catch (error) {
        setStatus(error.message || t("settings.save_unable"), true);
        showSaveFeedback(String(error.message || t("settings.save_unable")), true);
        setEngineStatus("unknown", String(error.message || t("settings.save_failed_short")), false);
        return false;
    } finally {
        setFormState(false);
    }
}

async function checkDemucsHealth() {
    if (!await saveSettings()) {
        return;
    }
    setFormState(true);
    setEngineStatus("checking", t("settings.checking_demucs"), false);
    setStatus(t("settings.checking_demucs"));
    try {
        const response = await fetch(DEMUCS_HEALTH_API);
        if (!response.ok) {
            throw new Error(t("settings.demucs_health_fetch_failed"));
        }
        const health = await response.json();
        applyDemucsHealthToUI(health);
        setStatus(t("settings.demucs_checked"), !health.healthy);
    } catch (error) {
        const health = {
            healthy: false,
            detail: String(error.message || t("settings.health_check_failed")),
        };
        applyDemucsHealthToUI(health);
        setStatus(health.detail, true);
        showSaveFeedback(health.detail, true);
    } finally {
        setFormState(false);
    }
}

const SETTINGS_SECTIONS_STORAGE_KEY = "karaoke.settings.sections";

function initializeSettingsSections() {
    const sections = Array.from(document.querySelectorAll("[data-settings-section]"));
    if (!sections.length) {
        return;
    }

    let storedState = {};
    try {
        const raw = localStorage.getItem(SETTINGS_SECTIONS_STORAGE_KEY);
        storedState = raw ? JSON.parse(raw) : {};
    } catch (_) {
        storedState = {};
    }

    sections.forEach((section) => {
        const key = section.dataset.settingsSection;
        if (Object.prototype.hasOwnProperty.call(storedState, key)) {
            section.open = Boolean(storedState[key]);
        } else {
            section.open = key === "processing";
        }

        section.addEventListener("toggle", () => {
            const nextState = sections.reduce((state, item) => {
                state[item.dataset.settingsSection] = item.open;
                return state;
            }, {});
            try {
                localStorage.setItem(SETTINGS_SECTIONS_STORAGE_KEY, JSON.stringify(nextState));
            } catch (_) {
                // The form remains usable when localStorage is unavailable.
            }
        });
    });

    document.querySelectorAll("[data-settings-docs-link]").forEach((link) => {
        link.addEventListener("click", (event) => event.stopPropagation());
    });
}

if (saveBtn) {
    saveBtn.addEventListener("click", saveSettings);
}
if (checkDemucsBtn) {
    checkDemucsBtn.addEventListener("click", checkDemucsHealth);
}
if (form) {
    form.addEventListener("input", syncDirtyState);
    form.addEventListener("change", syncDirtyState);
}
if (fields.demucs_output_format) {
    fields.demucs_output_format.addEventListener("change", updateDemucsOutputUi);
}
if (fields.separation_backend) {
    fields.separation_backend.addEventListener("change", updateSeparationBackendUi);
}
if (fields.whisperx_detect_language) {
    fields.whisperx_detect_language.addEventListener("change", updateWhisperxLanguageUi);
}
if (refreshYtdlpVersionBtn) {
    refreshYtdlpVersionBtn.addEventListener("click", checkYtdlpVersion);
}
if (updateYtdlpBtn) {
    updateYtdlpBtn.addEventListener("click", () => updateYtdlp("stable"));
}
if (updateYtdlpNightlyBtn) {
    updateYtdlpNightlyBtn.addEventListener("click", () => updateYtdlp("nightly"));
}
if (preloadWhisperxBtn) {
    preloadWhisperxBtn.addEventListener("click", preloadWhisperxModels);
}
if (proxyInfoBtn) {
    proxyInfoBtn.addEventListener("click", checkProxyInfo);
}
if (checkStorageUsageBtn) {
    checkStorageUsageBtn.addEventListener("click", checkStorageUsage);
}
if (storageCleanupBtn) {
    storageCleanupBtn.addEventListener("click", cleanupStorage);
}
if (demucsGcBtn) {
    demucsGcBtn.addEventListener("click", triggerDemucsGarbageCollection);
}

async function checkApplicationUpdate() {
    try {
        const response = await fetch(appUrl("/api/settings/update"), {cache: "no-store"});
        if (!response.ok) return;
        const update = await response.json();
        if (!update.update_available) return;
        document.getElementById("app-update-title").textContent =
            t("settings.update_available", {version: update.latest_version});
        document.getElementById("app-update-current").textContent =
            t("settings.update_installed", {version: update.current_version});
        document.getElementById("app-update-link").href = update.release_url;
        document.getElementById("app-update-banner").hidden = false;
    } catch {
        // Settings remain usable while the update endpoint is offline.
    }
}

checkApplicationUpdate();
initializeSettingsSections();

const persistedState = readPersistedEngineStatus();
if (persistedState?.state && persistedState?.detail) {
    setEngineStatus(persistedState.state, persistedState.detail, false);
}

updateWhisperxLanguageUi();
loadSettings();
checkYtdlpVersion();
