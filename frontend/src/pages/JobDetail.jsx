import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, ArrowRight, CircleAlert, CircleCheckBig, Save } from "lucide-react";
import { getVideoPresignedUrl } from "../api/client";
import { useToast } from "../components/Toast";
import StepProgress from "../components/StepProgress";
import { ConfirmDialog, Skeleton, StatusBadge } from "../components/ui";
import { formatTime } from "../utils/time";
import useJob from "../components/job/useJob";
import useVideoPlayer from "../components/job/useVideoPlayer";
import useSplitsEditor from "../components/job/useSplitsEditor";
import useTimestampEditor from "../components/job/useTimestampEditor";
import useFlagFeedback from "../components/job/useFlagFeedback";
import DetectionProgress from "../components/job/DetectionProgress";
import ProcessingProgress from "../components/job/ProcessingProgress";
import VideoPlayer from "../components/job/VideoPlayer";
import OverviewTimeline from "../components/job/OverviewTimeline";
import ClipTimeline from "../components/job/ClipTimeline";
import ClipEditorPanel from "../components/job/ClipEditorPanel";
import GamesSidebar from "../components/job/GamesSidebar";
import FlagModal from "../components/job/FlagModal";
import { CLIP_COLORS } from "../components/job/helpers";

/** Seconds of context shown on either side of the selected clip in the zoomed timeline. */
const CLIP_BUFFER = 120;

/** Job review screen ("/jobs/:id"): detection progress, split review/editing, processing. */
export default function JobDetail() {
  const { id: jobId } = useParams();
  const navigate = useNavigate();
  const toast = useToast();
  const [showProcessConfirm, setShowProcessConfirm] = useState(false);
  const { data: job, isLoading, isError } = useJob(jobId);

  const player = useVideoPlayer();
  const editor = useSplitsEditor({
    jobId,
    duration: player.duration,
    handleSeek: player.handleSeek,
    toast,
  });
  const tsEditor = useTimestampEditor({ setTimestampToValue: editor.setTimestampToValue });
  const flag = useFlagFeedback({
    jobId,
    selectedClipIdx: editor.selectedClipIdx,
    selectedClip: editor.selectedClip,
    splits: editor.splits,
    currentTime: player.currentTime,
    mergeClips: editor.mergeClips,
    toast,
  });

  const selectedColor =
    editor.selectedClipIdx === null ? null : CLIP_COLORS[editor.selectedClipIdx % CLIP_COLORS.length];

  const currentStep =
    job?.status === "detecting"
      ? "detecting"
      : job?.status === "review"
        ? "review"
        : job?.status === "processing"
          ? "processing"
          : job?.status === "done"
            ? "done"
            : job?.status === "error"
              ? "error"
              : "detecting";

  // Sync splits from the server and resolve a playable video URL whenever the job refreshes
  useEffect(() => {
    if (!job) return;
    editor.loadFromJob(job);
    if (job.vod_url) {
      getVideoPresignedUrl(job.vod_url)
        .then((url) => player.setVideoUrl(url))
        .catch((err) => console.error("Failed to get video URL:", err));
    }
  }, [job]);

  // Redirect to the clips page shortly after processing finishes
  useEffect(() => {
    if (job?.status === "done") {
      toast.success("All clips are ready! Redirecting...");
      const timer = setTimeout(() => navigate(`/jobs/${jobId}/clips`), 3000);
      return () => clearTimeout(timer);
    }
  }, [job?.status, jobId, navigate, toast]);

  const handleSelectClip = useCallback(
    (idx) => {
      const clip = editor.selectClip(idx);
      tsEditor.setEditingField(null);
      if (clip) player.seekToTime(clip.start_ts);
    },
    [editor, tsEditor, player],
  );

  /** Drag an IN/OUT marker on the zoomed clip timeline. */
  const handleMarkerDrag = useCallback(
    (field, e) => {
      if (!editor.selectedClip) return;
      e.preventDefault();
      e.stopPropagation();
      const track = e.currentTarget.parentElement;
      const origStart = editor.selectedClip.start_ts;
      const origEnd = editor.selectedClip.end_ts;
      const viewStart = Math.max(0, origStart - CLIP_BUFFER);
      const viewSpan = Math.min(player.duration, origEnd + CLIP_BUFFER) - viewStart;

      const onMouseMove = (moveEvent) => {
        const rect = track.getBoundingClientRect();
        const time = viewStart + Math.max(0, Math.min(1, (moveEvent.clientX - rect.left) / rect.width)) * viewSpan;
        const original = field === "start" ? origStart : origEnd;
        // Delta is relative to the position at drag start (the captured editor state)
        editor.adjustTimestamp(field, time - original);
      };
      const onMouseUp = () => {
        document.removeEventListener("mousemove", onMouseMove);
        document.removeEventListener("mouseup", onMouseUp);
      };
      document.addEventListener("mousemove", onMouseMove);
      document.addEventListener("mouseup", onMouseUp);
    },
    [editor, player.duration],
  );

  // Global keyboard shortcuts (ignored while typing in inputs/textareas)
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA") return;
      switch (e.key) {
        case " ":
          e.preventDefault();
          player.handlePlayPause();
          break;
        case "ArrowLeft":
          e.preventDefault();
          player.handleSkip(e.shiftKey ? -1 : -5);
          break;
        case "ArrowRight":
          e.preventDefault();
          player.handleSkip(e.shiftKey ? 1 : 5);
          break;
        case "ArrowUp":
          e.preventDefault();
          editor.goToPrevClip();
          break;
        case "ArrowDown":
          e.preventDefault();
          editor.goToNextClip();
          break;
        case "Enter":
          e.preventDefault();
          editor.approveAndNext();
          break;
        case "i":
        case "I":
          e.preventDefault();
          editor.setTimestampToCurrent("start", player.currentTime);
          toast.info("Start point set to current position");
          break;
        case "o":
        case "O":
          e.preventDefault();
          editor.setTimestampToCurrent("end", player.currentTime);
          toast.info("End point set to current position");
          break;
        case "[":
          e.preventDefault();
          if (editor.selectedClip) player.handleSeek(editor.selectedClip.start_ts);
          break;
        case "]":
          e.preventDefault();
          if (editor.selectedClip) player.handleSeek(editor.selectedClip.end_ts);
          break;
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [player, editor, toast]);

  const handleConfirmProcess = async () => {
    setShowProcessConfirm(false);
    await editor.handleProcessJob();
  };

  if (isLoading) {
    return (
      <div className="max-w-7xl mx-auto px-4 py-8">
        <StepProgress currentStep="detecting" />
        <div className="mt-8 space-y-6">
          <Skeleton className="h-8 w-64" />
          <Skeleton className="h-96 w-full" />
          <Skeleton className="h-24 w-full" />
        </div>
      </div>
    );
  }

  if (isError || !job) {
    return (
      <div className="max-w-7xl mx-auto px-4 py-8">
        <div className="bg-red-500/10 border border-red-500/30 rounded-xl p-5 flex gap-3">
          <CircleAlert className="text-red-400 shrink-0 mt-0.5" size={24} />
          <div>
            <h2 className="font-bold text-red-300 mb-1">Couldn't load this job</h2>
            <p className="text-red-200/70 text-sm">It may have been deleted, or there was a connection issue.</p>
          </div>
        </div>
        <Link
          to="/"
          className="flex items-center gap-1 text-sm text-slate-500 hover:text-slate-300 transition-colors mt-4"
        >
          <ArrowLeft size={14} /> Back to Dashboard
        </Link>
      </div>
    );
  }

  if (job.status === "detecting" || job.status === "uploading") {
    return <DetectionProgress jobId={jobId} />;
  }

  const canProcess = job.status === "review" && editor.splits.length > 0;
  const allApproved = editor.splits.length > 0 && editor.approvedClips.size === editor.splits.length;
  const unapprovedCount = editor.splits.length - editor.approvedClips.size;
  const scopedStart = editor.selectedClip ? Math.max(0, editor.selectedClip.start_ts - CLIP_BUFFER) : 0;
  const scopedEnd = editor.selectedClip
    ? Math.min(player.duration, editor.selectedClip.end_ts + CLIP_BUFFER)
    : player.duration;

  // Merge confirmation text (source clip absorbed into target clip)
  const mergeSource = editor.selectedClipIdx !== null ? editor.splits[editor.selectedClipIdx] : undefined;
  const mergeTargetIdx = flag.flagData.mergeTarget;
  const mergeTarget = mergeTargetIdx !== null ? editor.splits[mergeTargetIdx] : undefined;
  const mergeMessage =
    editor.selectedClipIdx !== null && mergeTargetIdx !== null && mergeSource && mergeTarget
      ? `Game ${editor.selectedClipIdx + 1} (${formatTime(mergeSource.start_ts)} – ${formatTime(mergeSource.end_ts)}) will be absorbed into Game ${mergeTargetIdx + 1} (${formatTime(mergeTarget.start_ts)} – ${formatTime(mergeTarget.end_ts)}). The merged clip will span ${formatTime(Math.min(mergeSource.start_ts, mergeTarget.start_ts))} – ${formatTime(Math.max(mergeSource.end_ts, mergeTarget.end_ts))}. This also reports the split to improve future AI detections.`
      : "Merge these clips together?";

  return (
    <div className="max-w-7xl mx-auto px-4 py-6">
      <StepProgress currentStep={currentStep} status={job.status} />

      <div className="mt-4 mb-4">
        <Link
          to="/"
          className="flex items-center gap-1 text-sm text-slate-500 hover:text-slate-300 transition-colors mb-2"
        >
          <ArrowLeft size={14} /> Dashboard
        </Link>
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-2xl font-bold text-slate-100">Review Game Splits</h2>
            <p className="text-sm text-slate-500 mt-1">
              {job.vod_filename} · {editor.splits.length} {editor.splits.length === 1 ? "game" : "games"} found
              {editor.approvedClips.size > 0 && (
                <span className="text-green-400 ml-2">
                  · {editor.approvedClips.size}/{editor.splits.length} approved
                </span>
              )}
            </p>
          </div>
          <StatusBadge status={job.status} />
        </div>
      </div>

      {job.status === "review" && (
        <div className="flex gap-4" style={{ minHeight: "calc(100vh - 220px)" }}>
          <GamesSidebar
            splits={editor.splits}
            selectedClipIdx={editor.selectedClipIdx}
            approvedClips={editor.approvedClips}
            onSelectClip={handleSelectClip}
            onRemoveClip={editor.handleRemoveClip}
            onAddSplit={() => editor.handleAddSplit(player.currentTime)}
            onAnalyze={editor.handleAnalyze}
            analyzing={editor.analyzing}
          />
          <div className="flex-1 space-y-3">
            <VideoPlayer
              ref={player.videoRef}
              videoUrl={player.videoUrl}
              currentTime={player.currentTime}
              duration={player.duration}
              isPlaying={player.isPlaying}
              playbackRate={player.playbackRate}
              volume={player.volume}
              isMuted={player.isMuted}
              onLoadedMetadata={player.handleLoadedMetadata}
              onTimeUpdate={player.handleTimeUpdate}
              onPlay={() => player.setIsPlaying(true)}
              onPause={() => player.setIsPlaying(false)}
              onPlayPause={player.handlePlayPause}
              onSkip={player.handleSkip}
              onSeek={player.handleSeek}
              onPlaybackRateChange={player.handlePlaybackRateChange}
              onVolumeChange={player.handleVolumeChange}
              onToggleMute={player.toggleMute}
              selectedClip={editor.selectedClip}
            >
              <OverviewTimeline
                splits={editor.splits}
                selectedClipIdx={editor.selectedClipIdx}
                duration={player.duration}
                currentTime={player.currentTime}
                onSeek={player.handleSeek}
                onSelectClip={handleSelectClip}
                selectedClip={editor.selectedClip}
                color={selectedColor}
                scopedStart={scopedStart}
                scopedEnd={scopedEnd}
              />
              {editor.selectedClip && (
                <ClipTimeline
                  selectedClip={editor.selectedClip}
                  color={selectedColor}
                  currentTime={player.currentTime}
                  duration={player.duration}
                  onSeek={player.handleSeek}
                  onMarkerDrag={handleMarkerDrag}
                  clipBuffer={CLIP_BUFFER}
                />
              )}
            </VideoPlayer>

            <ClipEditorPanel
              selectedClip={editor.selectedClip}
              selectedClipIdx={editor.selectedClipIdx}
              splitsLength={editor.splits.length}
              color={selectedColor}
              isApproved={editor.approvedClips.has(editor.selectedClipIdx)}
              editingField={tsEditor.editingField}
              tsInputValue={tsEditor.tsInputValue}
              tsInputError={tsEditor.tsInputError}
              tsInputRef={tsEditor.tsInputRef}
              onGoToPrev={editor.goToPrevClip}
              onGoToNext={editor.goToNextClip}
              onApproveAndNext={editor.approveAndNext}
              onUnapprove={editor.unapproveClip}
              onOpenFlag={flag.openFlagModal}
              onUpdateMetadata={editor.updateClipMetadata}
              onAdjustTimestamp={editor.adjustTimestamp}
              onSeek={player.handleSeek}
              onSetTimestampToCurrent={(field) => editor.setTimestampToCurrent(field, player.currentTime)}
              onStartTsEdit={tsEditor.startTsEdit}
              onInputChange={tsEditor.handleInputChange}
              onCommitTsEdit={tsEditor.commitTsEdit}
              onCancelTsEdit={tsEditor.cancelTsEdit}
              onRedetectRegion={editor.handleRedetectRegion}
              isRedetecting={editor.isRedetecting}
            />

            {/* Action bar */}
            <div className="flex items-center gap-3 bg-slate-900 border border-slate-800 rounded-xl px-4 py-3">
              {editor.localChanges && (
                <button
                  onClick={editor.handleSaveChanges}
                  className="flex items-center gap-1.5 px-4 py-2 bg-blue-600 hover:bg-blue-500 text-white text-sm font-medium rounded-lg transition-colors"
                >
                  <Save size={16} /> Save Changes
                </button>
              )}
              <div className="flex-1" />
              {!allApproved && editor.splits.length > 0 && (
                <span className="text-xs text-slate-500">
                  {unapprovedCount} game{unapprovedCount === 1 ? "" : "s"} still need review
                </span>
              )}
              <button
                onClick={() => setShowProcessConfirm(true)}
                disabled={!canProcess || editor.isProcessing}
                className={`flex items-center gap-2 px-6 py-2.5 text-sm font-medium rounded-lg transition-colors ${allApproved ? "bg-green-600 hover:bg-green-500 text-white" : "bg-green-600/50 hover:bg-green-600/70 text-white/80"} disabled:bg-slate-700 disabled:text-slate-500 disabled:cursor-not-allowed`}
              >
                {editor.isProcessing ? (
                  <>
                    <div className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                    Processing...
                  </>
                ) : (
                  <>
                    <CircleCheckBig size={18} />
                    Process {editor.splits.length} Clips
                    <ArrowRight size={16} />
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      )}

      {job.status === "processing" && <ProcessingProgress jobId={jobId} />}

      {job.status === "done" && (
        <div className="bg-green-500/10 border border-green-500/30 rounded-xl p-8 mt-6 text-center">
          <div className="w-14 h-14 bg-green-500/20 rounded-full flex items-center justify-center mx-auto mb-4">
            <CircleCheckBig className="text-green-400" size={28} />
          </div>
          <h3 className="text-lg font-semibold text-green-300 mb-1">Your clips are ready!</h3>
          <p className="text-green-200/60 text-sm mb-5">All games have been sliced and are waiting for you.</p>
          <Link
            to={`/jobs/${jobId}/clips`}
            className="inline-flex items-center gap-2 px-6 py-2.5 bg-green-600 hover:bg-green-500 text-white text-sm font-medium rounded-lg transition-colors shadow-lg shadow-green-500/10"
          >
            View & Download Clips <ArrowRight size={16} />
          </Link>
        </div>
      )}

      {job.status === "error" && (
        <div className="bg-red-500/10 border border-red-500/30 rounded-xl p-6 mt-6 flex gap-3">
          <CircleAlert className="text-red-400 shrink-0 mt-0.5" size={24} />
          <div>
            <h3 className="font-bold text-red-300 mb-1">Something went wrong</h3>
            <p className="text-red-200/70 text-sm">{job.error_message || "An unexpected error occurred."}</p>
          </div>
        </div>
      )}

      {!["review", "processing", "done", "error"].includes(job.status) && (
        <div className="bg-yellow-500/10 border border-yellow-500/30 rounded-xl p-6 mt-6 flex gap-3">
          <CircleAlert className="text-yellow-400 shrink-0 mt-0.5" size={24} />
          <div>
            <h3 className="font-bold text-yellow-300 mb-1">Waiting for detection...</h3>
            <p className="text-yellow-200/70 text-sm">
              Job status: {job.status}. The detection task may still be starting up. This page will update
              automatically.
            </p>
          </div>
        </div>
      )}

      <ConfirmDialog
        open={showProcessConfirm}
        title="Start processing?"
        message={`This will slice your VOD into ${editor.splits.length} clips${allApproved ? "" : ` (${unapprovedCount} not yet approved)`}, add the outro, and generate thumbnails.`}
        confirmLabel="Start Processing"
        variant="primary"
        onConfirm={handleConfirmProcess}
        onCancel={() => setShowProcessConfirm(false)}
      />
      <ConfirmDialog
        open={flag.showMergeConfirm}
        title="Merge clips?"
        message={mergeMessage}
        confirmLabel={flag.flagSubmitting ? "Merging..." : "Merge Clips"}
        variant="primary"
        onConfirm={flag.handleConfirmMerge}
        onCancel={() => {
          flag.setShowMergeConfirm(false);
        }}
      />
      <FlagModal
        isOpen={flag.showFlagModal}
        flagMode={flag.flagMode}
        flagData={flag.flagData}
        flagSubmitting={flag.flagSubmitting}
        selectedClipIdx={editor.selectedClipIdx}
        splits={editor.splits}
        currentTime={player.currentTime}
        onClose={() => flag.setShowFlagModal(false)}
        onSubmit={flag.handleSubmitFlag}
        onFlagModeChange={flag.setFlagMode}
        onFlagDataChange={flag.setFlagData}
      />
    </div>
  );
}
