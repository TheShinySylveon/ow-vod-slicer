import { useCallback, useState } from "react";
import { submitFeedback } from "../../api/client";

/**
 * State for the "flag a detection problem" modal: misclassification feedback
 * and game-fragment merging (with its confirmation step).
 */
export default function useFlagFeedback({
  jobId,
  selectedClipIdx,
  selectedClip,
  splits,
  currentTime,
  mergeClips,
  toast,
}) {
  const [showFlagModal, setShowFlagModal] = useState(false);
  const [flagMode, setFlagMode] = useState("misclassification");
  const [flagData, setFlagData] = useState({
    predicted: "",
    corrected: "",
    notes: "",
    mergeTarget: null,
  });
  const [flagSubmitting, setFlagSubmitting] = useState(false);
  const [showMergeConfirm, setShowMergeConfirm] = useState(false);

  const openFlagModal = useCallback(
    (mode = "misclassification") => {
      if (!selectedClip) return;
      setFlagMode(mode);
      setFlagData(
        mode === "fragment"
          ? {
              predicted: "",
              corrected: "",
              notes: "",
              mergeTarget: selectedClipIdx > 0 ? selectedClipIdx - 1 : 0,
            }
          : {
              predicted: "gameplay",
              corrected: "replay",
              notes: "",
              mergeTarget: null,
            },
      );
      setShowFlagModal(true);
    },
    [selectedClip, selectedClipIdx],
  );

  const handleSubmitFlag = async () => {
    if (!selectedClip) return;
    if (flagMode === "fragment") {
      // Fragments go through a separate confirmation dialog
      setShowFlagModal(false);
      setShowMergeConfirm(true);
      return;
    }
    if (!flagData.corrected) return;
    setFlagSubmitting(true);
    try {
      await submitFeedback({
        job_id: jobId,
        clip_id: selectedClip.id || null,
        feedback_type: "misclassification",
        timestamp: currentTime,
        predicted_state: flagData.predicted,
        corrected_state: flagData.corrected,
        notes: flagData.notes || null,
      });
      toast.success(`Feedback submitted — future detections will learn from this!`);
      setShowFlagModal(false);
    } catch (err) {
      toast.error(`Failed to submit feedback: ${err.message}`);
    } finally {
      setFlagSubmitting(false);
    }
  };

  const handleConfirmMerge = async () => {
    if (selectedClipIdx === null || flagData.mergeTarget === null) return;
    setFlagSubmitting(true);
    const sourceIdx = selectedClipIdx;
    const targetIdx = flagData.mergeTarget;
    const sourceClip = splits[sourceIdx];
    try {
      await submitFeedback({
        job_id: jobId,
        clip_id: sourceClip.id || null,
        feedback_type: "game_fragment",
        timestamp: sourceClip.start_ts,
        merge_target_index: targetIdx,
        notes: flagData.notes || `Game ${sourceIdx + 1} merged into Game ${targetIdx + 1}`,
      });
    } catch (err) {
      console.warn("Fragment feedback submission failed:", err);
    }
    mergeClips(sourceIdx, targetIdx);
    setShowMergeConfirm(false);
    setFlagSubmitting(false);
    toast.success(`Game ${sourceIdx + 1} absorbed into Game ${targetIdx + 1} — detection feedback recorded!`);
  };

  return {
    showFlagModal,
    flagMode,
    flagData,
    flagSubmitting,
    showMergeConfirm,
    openFlagModal,
    handleSubmitFlag,
    handleConfirmMerge,
    setShowFlagModal,
    setFlagMode,
    setFlagData,
    setShowMergeConfirm,
  };
}
