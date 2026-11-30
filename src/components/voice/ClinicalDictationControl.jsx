import React, { useEffect, useRef, useState } from 'react';
import {
    DictationController,
    SUPPORTED_DICTATION_LANGUAGES,
    requestClinicalCorrection,
} from '../../services/dictationController';

/**
 * Reusable Clinical Speech Dictation Control (WP2 + WP3 mandatory approval gate).
 *
 * SAFETY INVARIANT:
 * Captured speech is NEVER automatically sent to any clinical API. It runs clinical
 * ASR correction (`/api/voice/correct`) and opens an explicit review stage
 * (EDIT / APPROVE / RETRY / DISCARD); only APPROVE calls `onApprove(finalText)`.
 */
export default function ClinicalDictationControl({
    clinicalContext = 'patient_question',
    sessionId = null,
    mode = 'practice',
    disabled = false,
    compact = false,
    label = 'Dictate',
    onApprove,
    onReviewTranscript = requestClinicalCorrection,
}) {
    const [status, setStatus] = useState('idle');
    const [elapsedSeconds, setElapsedSeconds] = useState(0);
    const [audioLevel, setAudioLevel] = useState(0);
    const [language, setLanguage] = useState('en');
    const [errorMsg, setErrorMsg] = useState('');
    const [pendingReview, setPendingReview] = useState(null);
    const [editedText, setEditedText] = useState('');
    const [isEditing, setIsEditing] = useState(false);
    const [showOriginal, setShowOriginal] = useState(false);
    const [correcting, setCorrecting] = useState(false);

    const ctrlRef = useRef(null);
    const editRef = useRef(null);

    useEffect(() => {
        const ctrl = new DictationController({
            onState: (nextState, detail = {}) => {
                setStatus(nextState);
                if (typeof detail.elapsedSeconds === 'number') setElapsedSeconds(detail.elapsedSeconds);
                if (nextState === 'error') {
                    setErrorMsg(detail.message || 'Dictation error. Please retry or type manually.');
                } else if (nextState === 'listening' || nextState === 'idle') {
                    setErrorMsg('');
                }
            },
            onLevel: (lvl) => setAudioLevel(lvl),
        });
        ctrlRef.current = ctrl;
        return () => ctrl.cancel();
    }, []);

    const openReviewStage = async (dictResult) => {
        if (!dictResult?.rawTranscript) return;
        let reviewObj = {
            originalTranscript: dictResult.rawTranscript,
            correctedTranscript: dictResult.rawTranscript,
            materialChanges: [],
            uncertainTerms: [],
            safetyChecks: null,
            provider: dictResult.provider,
            language: dictResult.language,
            chunksProcessed: dictResult.chunksProcessed || 1,
        };

        if (typeof onReviewTranscript === 'function') {
            setCorrecting(true);
            try {
                const corrected = await onReviewTranscript({
                    rawTranscript: dictResult.rawTranscript,
                    language: dictResult.language,
                    clinicalContext,
                    mode,
                    sessionId,
                });
                if (corrected) {
                    reviewObj = { ...reviewObj, ...corrected };
                }
            } catch {
                // Keep raw transcript safely available for manual edit/approval
            } finally {
                setCorrecting(false);
            }
        }

        setPendingReview(reviewObj);
        setEditedText(reviewObj.correctedTranscript);
        setIsEditing(false);
        setShowOriginal(false);
    };

    const handleToggleRecord = async () => {
        const ctrl = ctrlRef.current;
        if (!ctrl || disabled) return;
        if (status === 'listening') {
            const res = await ctrl.stop();
            if (res) await openReviewStage(res);
            return;
        }
        setPendingReview(null);
        setErrorMsg('');
        await ctrl.start({ language, clinicalContext, sessionId });
    };

    const handleRetry = async () => {
        const ctrl = ctrlRef.current;
        if (!ctrl) return;
        setErrorMsg('');
        if (status === 'error' && ctrl.lastAudioGroups?.length) {
            const res = await ctrl.retryLastTranscription();
            if (res) await openReviewStage(res);
            return;
        }
        setPendingReview(null);
        await ctrl.start({ language, clinicalContext, sessionId });
    };

    const handleDiscard = () => {
        ctrlRef.current?.cancel();
        setPendingReview(null);
        setEditedText('');
        setIsEditing(false);
        setErrorMsg('');
        setStatus('idle');
    };

    const handleApprove = () => {
        const finalText = editedText.trim();
        if (!finalText) return;
        onApprove?.(finalText, pendingReview);
        setPendingReview(null);
        setEditedText('');
        setIsEditing(false);
        setStatus('idle');
    };

    const formatElapsed = (sec) => `${String(Math.floor(sec / 60)).padStart(2, '0')}:${String(sec % 60).padStart(2, '0')}`;

    return (
        <div className={`bvie-dictation-wrap ${compact ? 'bvie-dictation-compact' : ''}`} data-testid={`dictation-${clinicalContext}`}>
            <div className="bvie-dictation-bar">
                <button
                    type="button"
                    className={`bvie-mic-btn ${status === 'listening' ? 'listening' : ''}`}
                    disabled={disabled || status === 'processing' || status === 'requesting_mic' || correcting}
                    onClick={handleToggleRecord}
                    aria-pressed={status === 'listening'}
                    aria-label={status === 'listening' ? `Stop dictation (${clinicalContext})` : `${label} (${clinicalContext})`}
                >
                    <span aria-hidden="true">{status === 'listening' ? '⏹' : '🎙️'}</span>
                    <span>
                        {status === 'requesting_mic'
                            ? 'Requesting mic…'
                            : status === 'listening'
                                ? `Stop (${formatElapsed(elapsedSeconds)})`
                                : status === 'processing'
                                    ? 'Transcribing…'
                                    : correcting
                                        ? 'Checking clinical text…'
                                        : label}
                    </span>
                </button>

                {!compact && (
                    <select
                        className="bvie-lang-select"
                        aria-label="Dictation language"
                        value={language}
                        disabled={status === 'listening' || status === 'processing'}
                        onChange={(e) => setLanguage(e.target.value)}
                    >
                        {SUPPORTED_DICTATION_LANGUAGES.map((l) => (
                            <option key={l.code} value={l.code}>{l.label}</option>
                        ))}
                    </select>
                )}

                {status === 'listening' && (
                    <>
                        <div className="bvie-level-meter" aria-hidden="true" title="Microphone level">
                            <div className="bvie-level-fill" style={{ width: `${Math.max(12, Math.round(audioLevel * 100))}%` }} />
                        </div>
                        <button type="button" className="secondary small-btn" onClick={handleDiscard}>
                            Cancel
                        </button>
                    </>
                )}
            </div>

            {errorMsg && (
                <div className="bvie-dictation-error" role="alert">
                    <span>{errorMsg}</span>
                    <button type="button" className="text-action" onClick={handleRetry}>Retry</button>
                    <button type="button" className="text-action" onClick={handleDiscard}>Dismiss</button>
                </div>
            )}

            {pendingReview && (
                <div className="bvie-approval-card" role="region" aria-label="Transcript review and approval required">
                    <div className="bvie-approval-head">
                        <div>
                            <small className="bvie-approval-kicker">TRANSCRIPT REVIEW REQUIRED · NOT YET SUBMITTED</small>
                            <strong>Verify clinical accuracy before approving</strong>
                        </div>
                        <button
                            type="button"
                            className="text-action"
                            onClick={() => setShowOriginal((v) => !v)}
                        >
                            {showOriginal ? 'Hide original speech' : 'Compare original'}
                        </button>
                    </div>

                    {showOriginal && (
                        <div className="bvie-original-box">
                            <small>ORIGINAL SPEECH TRANSCRIPT</small>
                            <p>{pendingReview.originalTranscript}</p>
                        </div>
                    )}

                    {pendingReview.uncertainTerms?.length > 0 && (
                        <div className="bvie-flag-list" role="status">
                            <small>CONFIRM CLINICAL TERMS / DOSES / NEGATIONS:</small>
                            <div className="bvie-flag-chips">
                                {pendingReview.uncertainTerms.map((u, idx) => (
                                    <span key={idx} className="bvie-flag-chip" title={u.reason}>
                                        ⚠️ {u.term} ({u.category})
                                    </span>
                                ))}
                            </div>
                        </div>
                    )}

                    {pendingReview.materialChanges?.length > 0 && (
                        <div className="bvie-diff-list">
                            <small>CORRECTIONS APPLIED ({pendingReview.materialChanges.length}):</small>
                            <ul>
                                {pendingReview.materialChanges.map((ch, idx) => (
                                    <li key={idx}>
                                        <code>{ch.original}</code> → <code>{ch.corrected}</code> <span>({ch.reason})</span>
                                    </li>
                                ))}
                            </ul>
                        </div>
                    )}

                    <textarea
                        ref={editRef}
                        className="bvie-approval-textarea"
                        aria-label="Editable dictated clinical transcript"
                        rows={compact ? 2 : 3}
                        value={editedText}
                        readOnly={!isEditing && false}
                        onChange={(e) => {
                            setIsEditing(true);
                            setEditedText(e.target.value);
                        }}
                    />

                    <div className="bvie-approval-actions">
                        <button type="button" className="primary small-btn" disabled={!editedText.trim()} onClick={handleApprove}>
                            ✓ Approve
                        </button>
                        <button
                            type="button"
                            className="secondary small-btn"
                            onClick={() => {
                                setIsEditing(true);
                                editRef.current?.focus();
                            }}
                        >
                            ✎ Edit transcript
                        </button>
                        <button type="button" className="secondary small-btn" onClick={handleRetry}>
                            ↻ Retry
                        </button>
                        <button type="button" className="secondary small-btn" onClick={handleDiscard}>
                            ✕ Discard
                        </button>
                    </div>
                </div>
            )}
        </div>
    );
}
