import { forwardRef } from "react";
import { Pause, Play, SkipBack, SkipForward, Volume2, VolumeX } from "lucide-react";
import { formatTime } from "../../utils/time";

/** Video element plus transport controls; `children` render above the controls (timelines). */
const VideoPlayer = forwardRef(
  (
    {
      videoUrl,
      currentTime,
      duration,
      isPlaying,
      playbackRate,
      volume,
      isMuted,
      onLoadedMetadata,
      onTimeUpdate,
      onPlay,
      onPause,
      onPlayPause,
      onSkip,
      onSeek,
      onPlaybackRateChange,
      onVolumeChange,
      onToggleMute,
      selectedClip,
      children,
    },
    ref,
  ) => (
    <div className="bg-slate-900 border border-slate-800 rounded-xl overflow-hidden">
      <video
        ref={ref}
        src={videoUrl}
        onLoadedMetadata={onLoadedMetadata}
        onTimeUpdate={onTimeUpdate}
        onPlay={onPlay}
        onPause={onPause}
        className="w-full aspect-video bg-black"
      />
      <div className="px-4 py-3 space-y-2">
        {children}
        <div className="flex items-center gap-2">
          <button
            onClick={onPlayPause}
            className="p-2 bg-purple-600 hover:bg-purple-500 rounded-lg text-white transition-colors"
            title="Space to play/pause"
          >
            {isPlaying ? <Pause size={18} /> : <Play size={18} fill="white" />}
          </button>
          {/* Titles below intentionally contain the literal text backslash-u2190 / backslash-u2192 (as in the original build). */}
          <button
            onClick={() => onSkip(-5)}
            className="p-1.5 bg-slate-800 hover:bg-slate-700 rounded-md text-slate-400 transition-colors"
            title={"Skip back 5s (\\u2190 arrow)"}
          >
            <SkipBack size={16} />
          </button>
          <button
            onClick={() => onSkip(5)}
            className="p-1.5 bg-slate-800 hover:bg-slate-700 rounded-md text-slate-400 transition-colors"
            title={"Skip forward 5s (\\u2192 arrow)"}
          >
            <SkipForward size={16} />
          </button>
          {selectedClip && (
            <>
              <div className="w-px h-5 bg-slate-700" />
              <button
                onClick={() => onSeek(selectedClip.start_ts)}
                className="px-2 py-1 bg-green-800 hover:bg-green-700 rounded-md text-green-300 text-xs transition-colors"
                title="Jump to clip IN point ( [ )"
              >
                [ IN
              </button>
              <button
                onClick={() => onSeek(selectedClip.end_ts - 3)}
                className="px-2 py-1 bg-red-800 hover:bg-red-700 rounded-md text-red-300 text-xs transition-colors"
                title="Jump near clip OUT point ( ] )"
              >
                OUT ]
              </button>
            </>
          )}
          <div className="w-px h-5 bg-slate-700" />
          <button
            onClick={onToggleMute}
            className="p-1.5 bg-slate-800 hover:bg-slate-700 rounded-md text-slate-400 transition-colors"
          >
            {isMuted ? <VolumeX size={16} /> : <Volume2 size={16} />}
          </button>
          <input
            type="range"
            min="0"
            max="1"
            step="0.05"
            value={isMuted ? 0 : volume}
            onChange={(e) => onVolumeChange(parseFloat(e.target.value))}
            className="w-16 accent-purple-500"
          />
          <select
            value={playbackRate}
            onChange={(e) => onPlaybackRateChange(parseFloat(e.target.value))}
            className="bg-slate-800 hover:bg-slate-700 rounded-md px-2 py-1 text-slate-400 text-xs border-none cursor-pointer"
          >
            <option value={0.25}>0.25x</option>
            <option value={0.5}>0.5x</option>
            <option value={1}>1x</option>
            <option value={1.5}>1.5x</option>
            <option value={2}>2x</option>
          </select>
          <div className="flex-1 text-right text-sm text-slate-500 tabular-nums">
            {formatTime(currentTime)} / {formatTime(duration)}
          </div>
        </div>
      </div>
    </div>
  ),
);

VideoPlayer.displayName = "VideoPlayer";

export default VideoPlayer;
