import { useCallback, useState } from "react";
import { processJob, redetectRegion, startAnalysis, updateJobSplits } from "../../api/client";

const byStart = (a, b) => a.start_ts - b.start_ts;

/**
 * Local editing state for a job's detected game segments ("splits"):
 * selection, approval, timestamp adjustments, add/remove/merge, and saving.
 */
export default function useSplitsEditor({ jobId, duration, handleSeek, toast }) {
  const [splits, setSplits] = useState([]);
  const [selectedClipIdx, setSelectedClipIdx] = useState(null);
  const [approvedClips, setApprovedClips] = useState(new Set());
  const [localChanges, setLocalChanges] = useState(false);
  const [isProcessing, setIsProcessing] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [isRedetecting, setIsRedetecting] = useState(false);

  const selectedClip = selectedClipIdx === null ? null : splits[selectedClipIdx];

  const loadFromJob = useCallback((job) => {
    setSplits([...(job.clips || [])].sort(byStart));
  }, []);

  const selectClip = useCallback(
    (idx) => {
      if (idx < 0 || idx >= splits.length) return undefined;
      setSelectedClipIdx(idx);
      return splits[idx];
    },
    [splits],
  );

  const goToPrevClip = useCallback(() => {
    if (selectedClipIdx !== null && selectedClipIdx > 0) {
      const clip = selectClip(selectedClipIdx - 1);
      if (clip) handleSeek(clip.start_ts);
    }
  }, [selectedClipIdx, selectClip, handleSeek]);

  const goToNextClip = useCallback(() => {
    if (selectedClipIdx !== null && selectedClipIdx < splits.length - 1) {
      const clip = selectClip(selectedClipIdx + 1);
      if (clip) handleSeek(clip.start_ts);
    }
  }, [selectedClipIdx, splits.length, selectClip, handleSeek]);

  const approveAndNext = useCallback(() => {
    if (selectedClipIdx === null) return;
    setApprovedClips((prev) => new Set([...prev, selectedClipIdx]));
    toast.success(`Game ${selectedClipIdx + 1} approved`);
    if (selectedClipIdx < splits.length - 1) {
      const clip = selectClip(selectedClipIdx + 1);
      if (clip) handleSeek(clip.start_ts);
    }
  }, [selectedClipIdx, splits.length, selectClip, handleSeek, toast]);

  const unapproveClip = useCallback((idx) => {
    setApprovedClips((prev) => {
      const next = new Set(prev);
      next.delete(idx);
      return next;
    });
  }, []);

  /** Nudge the selected clip's start/end by `delta` seconds and seek to it. */
  const adjustTimestamp = useCallback(
    (field, delta) => {
      if (selectedClipIdx === null) return;
      const next = [...splits];
      const clip = { ...next[selectedClipIdx] };
      if (field === "start") {
        clip.start_ts = Math.max(0, clip.start_ts + delta);
        if (clip.start_ts >= clip.end_ts) clip.start_ts = clip.end_ts - 1;
      } else {
        clip.end_ts = Math.min(duration, clip.end_ts + delta);
        if (clip.end_ts <= clip.start_ts) clip.end_ts = clip.start_ts + 1;
      }
      next[selectedClipIdx] = clip;
      setSplits(next);
      setLocalChanges(true);
      handleSeek(field === "start" ? clip.start_ts : clip.end_ts);
    },
    [selectedClipIdx, splits, duration, handleSeek],
  );

  /** Set the selected clip's start/end to an absolute time (no seek). */
  const setTimestampToCurrent = useCallback(
    (field, time) => {
      if (selectedClipIdx === null) return;
      const next = [...splits];
      const clip = { ...next[selectedClipIdx] };
      if (field === "start") {
        clip.start_ts = time;
        if (clip.start_ts >= clip.end_ts) clip.start_ts = clip.end_ts - 1;
      } else {
        clip.end_ts = time;
        if (clip.end_ts <= clip.start_ts) clip.end_ts = clip.start_ts + 1;
      }
      next[selectedClipIdx] = clip;
      setSplits(next);
      setLocalChanges(true);
    },
    [selectedClipIdx, splits],
  );

  /** Set the selected clip's start/end to a value clamped to [0, duration], then seek to it. */
  const setTimestampToValue = useCallback(
    (field, value) => {
      if (selectedClipIdx === null) return;
      const time = Math.max(0, Math.min(duration, value));
      const next = [...splits];
      const clip = { ...next[selectedClipIdx] };
      if (field === "start") {
        clip.start_ts = time;
        if (clip.start_ts >= clip.end_ts) clip.start_ts = clip.end_ts - 1;
      } else {
        clip.end_ts = time;
        if (clip.end_ts <= clip.start_ts) clip.end_ts = clip.start_ts + 1;
      }
      next[selectedClipIdx] = clip;
      setSplits(next);
      setLocalChanges(true);
      handleSeek(field === "start" ? clip.start_ts : clip.end_ts);
    },
    [selectedClipIdx, splits, duration, handleSeek],
  );

  const updateClipMetadata = useCallback(
    (key, value) => {
      if (selectedClipIdx === null) return;
      const next = [...splits];
      next[selectedClipIdx] = { ...next[selectedClipIdx], [key]: value };
      setSplits(next);
      setLocalChanges(true);
    },
    [selectedClipIdx, splits],
  );

  const handleRemoveClip = useCallback(
    (idx) => {
      const next = splits.filter((_, i) => i !== idx);
      setSplits(next);
      setLocalChanges(true);
      if (selectedClipIdx === idx) {
        setSelectedClipIdx(next.length > 0 ? Math.min(idx, next.length - 1) : null);
      } else if (selectedClipIdx !== null && selectedClipIdx > idx) {
        setSelectedClipIdx(selectedClipIdx - 1);
      }
      // Shift approval indices down past the removed clip
      setApprovedClips((prev) => {
        const remapped = new Set();
        prev.forEach((i) => {
          if (i < idx) remapped.add(i);
          else if (i > idx) remapped.add(i - 1);
        });
        return remapped;
      });
      toast.info(`Game ${idx + 1} removed`);
    },
    [splits, selectedClipIdx, toast],
  );

  /** Insert a new game around `time` (30s before, 5min after) and select it. */
  const handleAddSplit = useCallback(
    (time) => {
      const newClip = {
        start_ts: Math.max(0, time - 30),
        end_ts: Math.min(duration, time + 300),
        order_index: splits.length,
      };
      const next = [...splits, newClip].sort(byStart);
      setSplits(next);
      setLocalChanges(true);
      const newIdx = next.findIndex((clip) => clip === newClip);
      setSelectedClipIdx(newIdx >= 0 ? newIdx : next.length - 1);
      toast.success(`New game added — adjust the start and end times`);
    },
    [duration, splits, toast],
  );

  /** Absorb clip `sourceIdx` into clip `targetIdx` (union of their time ranges). */
  const mergeClips = useCallback(
    (sourceIdx, targetIdx) => {
      const next = [...splits];
      const source = next[sourceIdx];
      const target = next[targetIdx];
      const merged = { ...target };
      merged.start_ts = Math.min(target.start_ts, source.start_ts);
      merged.end_ts = Math.max(target.end_ts, source.end_ts);
      next[targetIdx] = merged;
      const remaining = next.filter((_, i) => i !== sourceIdx);
      setApprovedClips((prev) => {
        const remapped = new Set();
        prev.forEach((i) => {
          if (i !== sourceIdx) {
            if (i < sourceIdx) remapped.add(i);
            else remapped.add(i - 1);
          }
        });
        return remapped;
      });
      setSplits(remaining);
      setLocalChanges(true);
      const newTargetIdx = targetIdx > sourceIdx ? targetIdx - 1 : targetIdx;
      setSelectedClipIdx(Math.min(newTargetIdx, remaining.length - 1));
    },
    [splits],
  );

  const hasOverlaps = useCallback(() => {
    const sorted = [...splits].sort(byStart);
    for (let i = 1; i < sorted.length; i++) {
      if (sorted[i].start_ts < sorted[i - 1].end_ts) return true;
    }
    return false;
  }, [splits]);

  const saveSplits = async () => {
    const res = await updateJobSplits(
      jobId,
      splits.map((clip, i) => ({
        start_ts: clip.start_ts,
        end_ts: clip.end_ts,
        order_index: i,
        hero: clip.hero || null,
        map_name: clip.map_name || null,
        game_result: clip.game_result || null,
      })),
    );
    const saved = [...(res.data?.clips || [])].sort(byStart);
    if (saved.length > 0) setSplits(saved);
    setLocalChanges(false);
    return res;
  };

  const handleSaveChanges = async () => {
    try {
      for (let i = 0; i < splits.length; i++) {
        if (splits[i].start_ts >= splits[i].end_ts) {
          toast.error(`Game ${i + 1} has invalid times (start must be before end)`);
          return;
        }
      }
      await saveSplits();
      if (hasOverlaps()) {
        toast.success(`Saved! Some games still overlap — fix them before processing.`);
      } else {
        toast.success(`Split points saved!`);
      }
    } catch (err) {
      toast.error(`Failed to save: ${err.message}`);
    }
  };

  const handleProcessJob = async () => {
    for (let i = 0; i < splits.length; i++) {
      if (splits[i].start_ts >= splits[i].end_ts) {
        toast.error(`Game ${i + 1} has invalid times (start must be before end)`);
        return;
      }
    }
    if (hasOverlaps()) {
      toast.error(`Games overlap! Fix overlapping segments before processing.`);
      return;
    }
    setIsProcessing(true);
    try {
      if (localChanges) await saveSplits();
      await processJob(jobId);
      toast.info(`Processing started! This may take a few minutes...`);
    } catch (err) {
      toast.error(`Failed to start processing: ${err.message}`);
      setIsProcessing(false);
    }
  };

  const handleAnalyze = async () => {
    setAnalyzing(true);
    try {
      await startAnalysis(jobId);
      toast.info(`AI analysis started! YouTube metadata (title, description, tags) will appear shortly.`);
    } catch (err) {
      toast.error(`Failed to start analysis: ${err.message}`);
    } finally {
      setAnalyzing(false);
    }
  };

  const handleRedetectRegion = async () => {
    if (selectedClipIdx === null || !selectedClip) return;
    setIsRedetecting(true);
    try {
      const startTime = selectedClip.start_ts;
      const endTime = selectedClip.end_ts;
      let clipId = selectedClip.id;
      // Unsaved edits: save first so the clip being replaced has a real id
      if (localChanges) {
        const saved = [...((await saveSplits()).data?.clips || [])].sort(byStart);
        clipId = selectedClipIdx < saved.length ? saved[selectedClipIdx].id : null;
      }
      await redetectRegion(jobId, startTime, endTime, clipId ? [clipId] : null);
      toast.info(`Region re-detection started! The clip list will update when complete.`);
    } catch (err) {
      toast.error(`Re-detection failed: ${err.message}`);
    } finally {
      setIsRedetecting(false);
    }
  };

  return {
    splits,
    selectedClipIdx,
    selectedClip,
    approvedClips,
    localChanges,
    isProcessing,
    analyzing,
    loadFromJob,
    selectClip,
    setSelectedClipIdx,
    goToPrevClip,
    goToNextClip,
    approveAndNext,
    unapproveClip,
    adjustTimestamp,
    setTimestampToCurrent,
    setTimestampToValue,
    updateClipMetadata,
    handleRemoveClip,
    handleAddSplit,
    mergeClips,
    hasOverlaps,
    handleSaveChanges,
    handleProcessJob,
    handleAnalyze,
    handleRedetectRegion,
    isRedetecting,
  };
}
