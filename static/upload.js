/**
 * Media Upload Page Logic
 */

document.addEventListener('DOMContentLoaded', () => {
    const appUrl = window.KaraokeURLs?.appUrl || ((path) => path);
    const apiBase = window.KaraokeURLs?.basePath || "";
    const t = window.KaraokeI18n?.t?.bind(window.KaraokeI18n) || ((key, params = {}) => key);
    const uploadForm = document.getElementById('upload-form');
    const fileInput = document.getElementById('file-input');
    const dropZone = document.getElementById('drop-zone');
    const dropZoneText = document.getElementById('drop-zone-text');
    const filePreview = document.getElementById('file-preview');
    const fileName = document.getElementById('file-name');
    const fileSize = document.getElementById('file-size');
    const fileTypeIcon = document.getElementById('file-type-icon');
    const removeFileBtn = document.getElementById('remove-file');
    const addToQueueToggle = document.getElementById('add-to-queue');
    
    const progressContainer = document.getElementById('progress-container');
    const progressStatus = document.getElementById('progress-status');
    const progressPercent = document.getElementById('progress-percent');
    const progressBar = document.getElementById('progress-bar');
    const submitBtn = document.getElementById('submit-btn');
    const videoExtensions = new Set(['mp4', 'webm', 'mkv', 'mov', 'avi', 'm4v']);
    const archiveExtensions = new Set(['zip']);

    let selectedFile = null;
    const titleInput = document.getElementById('song-title');
    const artistInput = document.getElementById('artist-name');
    let tagPreview = Promise.resolve();
    const inferMetadataBtn = document.getElementById('infer-metadata-btn');
    const uploadAutopilotBtn = document.getElementById('upload-autopilot-btn');
    let autopilotRunning = false;

    // --- Lyrics Manager Setup ---
    let lyricsManager = null;
    let lyricsUIAdapter = null;
    const uploadLyricsSection = document.getElementById('upload-lyrics-section');
    const uploadAiToggle = document.getElementById('upload-ai-toggle');
    const uploadAiStatus = document.getElementById('upload-ai-status');
    const uploadLyricsToggle = document.getElementById('upload-lyrics-toggle');
    const uploadLyricsAlignToggle = document.getElementById('upload-lyrics-align-toggle');
    const uploadLyricsAlignStatus = document.getElementById('upload-lyrics-align-status');
    let demucsHealth = { healthy: false, detail: t('karaoke.checking_availability') };
    let demucsHealthPromise = null;

    function applyDemucsAvailability() {
        if (!uploadAiToggle) return;
        uploadAiToggle.disabled = !demucsHealth.healthy;
        if (!demucsHealth.healthy) {
            uploadAiToggle.checked = false;
        }
        if (uploadAiStatus) {
            uploadAiStatus.textContent = demucsHealth.healthy
                ? t('karaoke.available')
                : t('karaoke.unavailable_detail', { detail: demucsHealth.detail });
        }
        updateUploadLyricsAlignmentControls();
    }

    function setSwitchToggleState(toggle, checked, disabled) {
        if (!toggle) return;
        toggle.disabled = Boolean(disabled);
        toggle.setAttribute('aria-disabled', String(Boolean(disabled)));
        if (toggle.getAttribute('aria-checked') !== String(Boolean(checked))) {
            toggle.setAttribute('aria-checked', String(Boolean(checked)));
        }
        toggle.classList.toggle('opacity-60', Boolean(disabled));
        toggle.classList.toggle('cursor-not-allowed', Boolean(disabled));
        toggle.classList.toggle('bg-primary', Boolean(checked) && !disabled);
        toggle.classList.toggle('bg-surface-container-highest', !Boolean(checked) || Boolean(disabled));
        const knob = toggle.querySelector('span');
        if (knob) {
            knob.classList.toggle('translate-x-5', Boolean(checked));
            knob.classList.toggle('translate-x-0', !Boolean(checked));
        }
    }

    async function refreshDemucsHealth() {
        if (uploadAiToggle) {
            uploadAiToggle.disabled = true;
        }
        if (uploadAiStatus) {
            uploadAiStatus.textContent = t('karaoke.checking_availability');
        }
        try {
            const response = await fetch(appUrl('/api/settings/demucs-health'));
            if (!response.ok) {
                throw new Error(t('queue.demucs_health_failed'));
            }
            demucsHealth = await response.json();
        } catch (error) {
            demucsHealth = {
                healthy: false,
                detail: error instanceof Error ? error.message : t('queue.demucs_unavailable'),
            };
        }
        applyDemucsAvailability();
        return demucsHealth;
    }

    function ensureDemucsHealth() {
        if (demucsHealth.healthy) {
            return Promise.resolve(demucsHealth);
        }
        if (!demucsHealthPromise) {
            demucsHealthPromise = refreshDemucsHealth().finally(() => {
                demucsHealthPromise = null;
            });
        }
        return demucsHealthPromise;
    }

    function initializeUploadLyricsManager() {
        if (lyricsManager) return;
        
        lyricsManager = new LyricsManager({ apiBase });
        lyricsUIAdapter = new LyricsUIAdapter(lyricsManager, {
            titleInput: '#upload-lyrics-title',
            artistInput: '#upload-lyrics-artist',
            textarea: '#upload-lyrics-textarea',
            stateLabel: '#upload-lyrics-status',
            providerLabel: '#upload-lyrics-provider',
            searchBtn: '#upload-lyrics-search-btn',
            googleLink: '#upload-lyrics-google-btn',
            uploadBtn: '#upload-lyrics-upload-btn',
            downgradeBtn: '#upload-lyrics-downgrade-btn',
            upgradeHint: '#upload-lyrics-upgrade-hint',
            ffsubsyncToggle: '#upload-lyrics-ffsubsync-toggle',
            fileInput: '#upload-lyrics-file',
            whisperxLanguageInput: '#upload-lyrics-whisperx-language-code',
            processLinesToggle: '#lyrics-process-lines-toggle',
            processLinesDetail: '#lyrics-process-lines-detail',
            maxLineLengthInput: '#lyrics-max-line-length',
            maxLineLengthCjkInput: '#lyrics-max-line-length-cjk',
            panel: '#upload-lyrics-form-section'
        });
        lyricsUIAdapter.initialize();
        lyricsManager.on(() => updateUploadLyricsAlignmentControls());
        syncUploadLyricsMetadata();
    }

    function updateUploadLyricsAlignmentControls() {
        if (!uploadLyricsAlignToggle || !lyricsManager) return;
        const state = lyricsManager.getState();
        const hasText = Boolean((state.text || '').trim());
        const jsonLyrics = state.format === 'json';
        const ttmlLyrics = LyricsManager.isWordSyncedFormat(state.format);
        const canAlign = Boolean(state.lyricsEnabled && hasText && !jsonLyrics && !ttmlLyrics && demucsHealth.healthy);
        const alignRequested = Boolean(state.alignLyricsRequested);
        if (!canAlign && alignRequested) {
            lyricsManager.setAlignLyricsRequested(false);
        }
        // Word-synced lyrics keep their rewrap setting even though WhisperX is skipped.
        if (!canAlign && !ttmlLyrics && state.processLyricsLines) {
            lyricsManager.setLineProcessingSettings(false);
        }
        setSwitchToggleState(uploadLyricsAlignToggle, Boolean(canAlign && alignRequested), !canAlign);
        if (uploadLyricsAlignStatus) {
            if (!demucsHealth.healthy) {
                uploadLyricsAlignStatus.textContent = t('lyrics.align_demucs_unavailable');
            } else if (jsonLyrics) {
                uploadLyricsAlignStatus.textContent = t('lyrics.align_json_unsupported');
            } else if (ttmlLyrics) {
                uploadLyricsAlignStatus.textContent = t('lyrics.align_xml_skipped');
            } else if (!hasText) {
                uploadLyricsAlignStatus.textContent = t('lyrics.align_requires_text');
            } else {
                uploadLyricsAlignStatus.textContent = t('lyrics.align_available');
            }
        }
    }

    function syncUploadLyricsMetadata() {
        if (!lyricsManager) return;
        const title = document.getElementById('song-title')?.value || '';
        const artist = document.getElementById('artist-name')?.value || '';
        lyricsManager.setMetadata(title, artist, title);
    }

    // --- Metadata Inference ---

    function parseMetadataFromFilename(filename) {
        const stem = filename.replace(/\.[^/.]+$/, "");
        const parts = stem.split(' - ');
        if (parts.length >= 2) {
            return {
                artist: parts[0].trim(),
                title: parts.slice(1).join(' - ').trim(),
                stem,
            };
        }
        return {
            artist: '',
            title: stem,
            stem,
        };
    }

    async function previewMp3Tags(file) {
        try {
            const header = new Uint8Array(await file.slice(0, 10).arrayBuffer());
            let block;
            if (header.length === 10 && String.fromCharCode(...header.slice(0, 3)) === 'ID3') {
                // ID3v2 stores the payload length in four seven-bit bytes.
                const size = 10 + header.slice(6).reduce((n, byte) => n * 128 + byte, 0);
                if (size > file.size || size > 4 * 1024 * 1024 || header.slice(6).some(b => b > 127)) return;
                block = file.slice(0, size);
            } else {
                block = file.slice(-128);
                if (await block.slice(0, 3).text() !== 'TAG') return;
            }
            const body = new FormData();
            body.append('file', block, 'tags.mp3');
            const response = await fetch(appUrl('/api/media/id3'), {method: 'POST', body});
            if (!response.ok) return;
            const tags = await response.json();
            if (selectedFile !== file) return;
            if (!titleInput.value && tags.title) titleInput.value = tags.title;
            if (!artistInput.value && tags.artist) artistInput.value = tags.artist;
            syncUploadLyricsMetadata();
        } catch (error) {
            console.warn('MP3 tag preview failed', error);
        }
    }

    async function inferMetadataViaAPI(filename, fillMissing = false) {
        const { stem } = parseMetadataFromFilename(filename);
        
        try {
            inferMetadataBtn.disabled = true;
            const response = await fetch(appUrl(`/api/search/infer?title=${encodeURIComponent(stem)}`));
            if (!response.ok) {
                throw new Error(`API error: ${response.status}`);
            }
            const data = await response.json();
            if (selectedFile?.name !== filename) return;
            if (!fillMissing || !titleInput.value.trim()) titleInput.value = data.title;
            if (!fillMissing || !artistInput.value.trim()) artistInput.value = data.artist || '';
            syncUploadLyricsMetadata();
        } catch (error) {
            console.error('Metadata inference failed:', error);
            showToast(t('upload.infer_failed'), true);
        } finally {
            if (!autopilotRunning) {
                inferMetadataBtn.disabled = false;
            }
        }
    }

    function dispatchCheckboxChange(toggle, checked) {
        if (!toggle || toggle.checked === checked) return;
        toggle.checked = checked;
        toggle.dispatchEvent(new Event('change', { bubbles: true }));
    }

    function setAutopilotBusy(busy) {
        autopilotRunning = busy;
        if (uploadAutopilotBtn) {
            uploadAutopilotBtn.disabled = busy;
        }
        if (inferMetadataBtn) {
            inferMetadataBtn.disabled = busy;
        }
    }

    async function runUploadAutopilot() {
        if (autopilotRunning) return;
        if (!selectedFile) {
            showToast(t('upload.select_file'), true);
            return;
        }

        const ext = selectedFile.name.split('.').pop().toLowerCase();
        if (archiveExtensions.has(ext)) {
            showToast(t('upload.autopilot_zip_unsupported'), true);
            return;
        }

        setAutopilotBusy(true);
        try {
            const file = selectedFile;
            await tagPreview;
            if (selectedFile !== file) return;
            if (!titleInput.value.trim()) await inferMetadataViaAPI(file.name, true);

            await ensureDemucsHealth();
            if (!demucsHealth.healthy || !uploadAiToggle || uploadAiToggle.disabled) {
                showToast(t('upload.autopilot_demucs_unavailable', { detail: demucsHealth.detail }), true);
                return;
            }

            dispatchCheckboxChange(uploadAiToggle, true);
            initializeUploadLyricsManager();
            dispatchCheckboxChange(uploadLyricsToggle, true);
            syncUploadLyricsMetadata();

            if (!lyricsManager) {
                showToast(t('lyrics.search_failed'), true);
                return;
            }

            await lyricsManager.resolve('manual');
            const state = lyricsManager.getState();
            if (!(state.text || '').trim()) {
                showToast(t('upload.autopilot_no_lyrics'), true);
                return;
            }

            updateUploadLyricsAlignmentControls();
            if (!uploadLyricsAlignToggle || uploadLyricsAlignToggle.disabled) {
                showToast(t('upload.autopilot_alignment_unavailable'), true);
                return;
            }

            lyricsManager.setAlignLyricsRequested(true);
            showToast(t('upload.autopilot_ready'));
        } catch (error) {
            console.error('Upload autopilot failed:', error);
            showToast(t('upload.autopilot_failed'), true);
        } finally {
            setAutopilotBusy(false);
        }
    }

    if (inferMetadataBtn) {
        inferMetadataBtn.addEventListener('click', (e) => {
            e.preventDefault();
            if (selectedFile) {
                inferMetadataViaAPI(selectedFile.name);
            }
        });
    }
    if (uploadAutopilotBtn) {
        uploadAutopilotBtn.addEventListener('click', (e) => {
            e.preventDefault();
            runUploadAutopilot();
        });
    }

    // --- Upload Lyrics Toggle Handlers ---
    if (uploadLyricsSection) {
        uploadLyricsSection.style.display = '';
    }
    initializeUploadLyricsManager();

    if (uploadLyricsToggle) {
        uploadLyricsToggle.addEventListener('change', () => {
            initializeUploadLyricsManager();
            if (lyricsManager) {
                syncUploadLyricsMetadata();
                lyricsManager.setEnabled(uploadLyricsToggle.checked);
            }
        });
    }
    if (uploadLyricsAlignToggle) {
        uploadLyricsAlignToggle.addEventListener('click', (e) => {
            e.preventDefault();
            initializeUploadLyricsManager();
            if (lyricsManager) {
                const currentState = lyricsManager.getState();
                lyricsManager.setAlignLyricsRequested(!currentState.alignLyricsRequested);
            }
        });
    }

    document.getElementById('song-title')?.addEventListener('input', syncUploadLyricsMetadata);
    document.getElementById('artist-name')?.addEventListener('input', syncUploadLyricsMetadata);

    // --- Drag & Drop Handlers ---

    ['dragenter', 'dragover', 'dragleave', 'drop'].forEach(eventName => {
        dropZone.addEventListener(eventName, (e) => {
            e.preventDefault();
            e.stopPropagation();
        }, false);
    });

    ['dragenter', 'dragover'].forEach(eventName => {
        dropZone.addEventListener(eventName, () => {
            dropZone.classList.add('border-primary/60', 'bg-surface-container-low/80');
        }, false);
    });

    ['dragleave', 'drop'].forEach(eventName => {
        dropZone.addEventListener(eventName, () => {
            dropZone.classList.remove('border-primary/60', 'bg-surface-container-low/80');
        }, false);
    });

    dropZone.addEventListener('drop', (e) => {
        const dt = e.dataTransfer;
        const files = dt.files;
        handleFiles(files);
    });

    fileInput.addEventListener('change', (e) => {
        handleFiles(e.target.files);
    });

    function handleFiles(files) {
        if (files.length > 0) {
            const file = files[0];
            const ext = file.name.split('.').pop().toLowerCase();
            if (['mp3', 'mp4', 'webm', 'mkv', 'mov', 'avi', 'm4v', 'zip'].includes(ext)) {
                if (selectedFile) {
                    titleInput.value = '';
                    artistInput.value = '';
                    syncUploadLyricsMetadata();
                }
                selectedFile = file;
                titleInput.required = ext !== 'mp3';
                tagPreview = ext === 'mp3' ? previewMp3Tags(file) : Promise.resolve();
                if (ext === 'zip') {
                    const metadata = parseMetadataFromFilename(file.name);
                    if (titleInput && metadata.title) {
                        titleInput.value = metadata.title;
                    }
                    if (artistInput) {
                        artistInput.value = metadata.artist;
                    }
                    syncUploadLyricsMetadata();
                }
                updateFilePreview();
            } else {
                showToast(t('upload.supported_formats'), true);
            }
        }
    }

    function updateFilePreview() {
        if (selectedFile) {
            fileName.textContent = selectedFile.name;
            fileSize.textContent = (selectedFile.size / (1024 * 1024)).toFixed(2) + ' MB';
            
            const ext = selectedFile.name.split('.').pop().toLowerCase();
            const isArchive = archiveExtensions.has(ext);
            const isVideo = videoExtensions.has(ext);
            fileTypeIcon.textContent = isArchive ? 'folder_zip' : isVideo ? 'movie' : 'music_note';
            
            dropZoneText.classList.add('hidden');
            filePreview.classList.remove('hidden');
        } else {
            dropZoneText.classList.remove('hidden');
            filePreview.classList.add('hidden');
        }
    }

    removeFileBtn.addEventListener('click', (e) => {
        e.preventDefault();
        e.stopPropagation();
        selectedFile = null;
        fileInput.value = '';
        titleInput.value = '';
        artistInput.value = '';
        syncUploadLyricsMetadata();
        updateFilePreview();
    });

    dropZone.addEventListener('click', (e) => {
        if (e.target === fileInput || e.target.closest('#remove-file')) {
            return;
        }
        fileInput.click();
    });

    // --- Form Submission ---

    uploadForm.addEventListener('submit', async (e) => {
        e.preventDefault();

        if (!selectedFile) {
            showToast(t('upload.select_file'), true);
            return;
        }

        const title = document.getElementById('song-title').value;
        const artist = document.getElementById('artist-name').value;
        const addToQueue = addToQueueToggle?.checked ?? true;

        const formData = new FormData();
        formData.append('file', selectedFile);
        formData.append('title', title);
        formData.append('artist', artist);
        formData.append('add_to_queue', addToQueue);
        formData.append('is_karaoke', Boolean(uploadAiToggle?.checked));

        // Add lyrics if available
        if (lyricsManager && lyricsManager.state.lyricsEnabled) {
            syncUploadLyricsMetadata();
            const lyricsPayload = lyricsManager.getLyricsSubmissionPayload();
            if (lyricsPayload) {
                formData.append('lyrics_text', lyricsPayload.lyrics_text);
                formData.append('lyrics_format', lyricsPayload.lyrics_format);
                formData.append('align_lyrics', Boolean(lyricsPayload.align_lyrics));
                formData.append('ffsubsync_lyrics', Boolean(lyricsUIAdapter?.isFfsubsyncRequested()));
                formData.append('process_lyrics_lines', Boolean(lyricsPayload.process_lyrics_lines));
                if (lyricsPayload.process_lyrics_lines) {
                    formData.append('max_line_length', String(lyricsPayload.max_line_length));
                    formData.append('max_line_length_cjk', String(lyricsPayload.max_line_length_cjk));
                }
                if (lyricsPayload.whisperx_align_language_override) {
                    formData.append(
                        'whisperx_align_language_override',
                        lyricsPayload.whisperx_align_language_override
                    );
                }
            }
        }

        try {
            submitBtn.disabled = true;
            progressContainer.classList.remove('hidden');
            updateProgress(0, t('upload.connecting'));

            const xhr = new XMLHttpRequest();
            xhr.open('POST', appUrl('/api/media/upload'), true);

            xhr.upload.onprogress = (e) => {
                if (e.lengthComputable) {
                    const percent = Math.round((e.loaded / e.total) * 100);
                    updateProgress(percent, percent < 100 ? t('upload.uploading') : t('upload.processing'));
                }
            };

            xhr.onload = () => {
                if (xhr.status === 200) {
                    let response = {};
                    try {
                        response = JSON.parse(xhr.responseText);
                    } catch (parseError) {
                        console.error('Upload success response parse failed:', parseError);
                    }

                    const finalizeRedirect = () => {
                        const taskId = Number(response.karaoke_task_id);
                        const target = Number.isFinite(taskId) && taskId > 0
                            ? `/media?task_id=${taskId}`
                            : '/media';
                        window.location.href = appUrl(target);
                    };

                    if (response.karaoke_warning) {
                        const warningKey = response.karaoke_warning === 'demucs_offline'
                            ? 'karaoke.saved_without_processing'
                            : 'karaoke.saved_task_start_failed';
                        showToast(t(warningKey, {
                            detail: response.karaoke_warning_detail || t('queue.demucs_unavailable'),
                        }), true);
                        window.setTimeout(finalizeRedirect, 1800);
                    } else if (response.ffsubsync_warning) {
                        const ffsubsyncWarningKeys = {
                            ffsubsync_unavailable: 'lyrics.ffsubsync_warning_ffsubsync_unavailable',
                            ffsubsync_requires_word_synced_json: 'lyrics.ffsubsync_warning_ffsubsync_requires_word_synced_json',
                            ffsubsync_requires_vocals: 'lyrics.ffsubsync_warning_ffsubsync_requires_vocals',
                        };
                        showToast(t(ffsubsyncWarningKeys[response.ffsubsync_warning] || 'lyrics.ffsubsync_warning_generic'), true);
                        window.setTimeout(finalizeRedirect, 1800);
                    } else {
                        finalizeRedirect();
                    }
                } else {
                    let errorMessage = t('upload.upload_failed');
                    try {
                        const error = JSON.parse(xhr.responseText);
                        errorMessage = error.detail || errorMessage;
                    } catch (parseError) {
                        console.error('Upload error response parse failed:', parseError);
                    }
                    showToast(errorMessage, true);
                    submitBtn.disabled = false;
                }
            };

            xhr.onerror = () => {
                showToast(t('upload.network_error'), true);
                submitBtn.disabled = false;
            };

            xhr.send(formData);

        } catch (err) {
            console.error('Upload error:', err);
            showToast(t('upload.unexpected_error'), true);
            submitBtn.disabled = false;
        }
    });

    function updateProgress(percent, status) {
        progressPercent.textContent = percent + '%';
        progressStatus.textContent = status;
        progressBar.style.width = percent + '%';
    }

    function resetForm() {
        uploadForm.reset();
        selectedFile = null;
        fileInput.value = '';
        updateFilePreview();
        progressContainer.classList.add('hidden');
        submitBtn.disabled = false;
    }

    function showToast(message, isError = false) {
        const toast = document.getElementById('upload-toast');
        const text = document.getElementById('upload-toast-text');
        
        text.textContent = message;
        toast.classList.toggle('border-error/30', isError);
        toast.classList.toggle('border-primary/30', !isError);
        toast.classList.remove('opacity-0', 'translate-y-3');
        
        setTimeout(() => {
            toast.classList.add('opacity-0', 'translate-y-3');
        }, 3000);
    }

    applyDemucsAvailability();
    demucsHealthPromise = refreshDemucsHealth().finally(() => {
        demucsHealthPromise = null;
    });
});
