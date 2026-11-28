import { useCallback, useRef, useState } from "react";

/** State and controls for the job review <video> element. */
export default function useVideoPlayer() {
  const videoRef = useRef(null);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [playbackRate, setPlaybackRate] = useState(1);
  const [volume, setVolume] = useState(1);
  const [isMuted, setIsMuted] = useState(false);
  const [videoUrl, setVideoUrl] = useState(null);

  const handleLoadedMetadata = useCallback(() => {
    if (videoRef.current) setDuration(videoRef.current.duration);
  }, []);

  const handleTimeUpdate = useCallback(() => {
    if (videoRef.current) setCurrentTime(videoRef.current.currentTime);
  }, []);

  const handlePlayPause = useCallback(() => {
    if (!videoRef.current) return;
    if (isPlaying) videoRef.current.pause();
    else videoRef.current.play();
    setIsPlaying(!isPlaying);
  }, [isPlaying]);

  const handleSeek = useCallback((time) => {
    if (!videoRef.current) return;
    videoRef.current.currentTime = time;
    setCurrentTime(time);
  }, []);

  const handleSkip = useCallback(
    (seconds) => {
      if (!videoRef.current) return;
      const total = videoRef.current.duration || 0;
      const now = videoRef.current.currentTime || 0;
      handleSeek(Math.max(0, Math.min(now + seconds, total)));
    },
    [handleSeek],
  );

  const handlePlaybackRateChange = useCallback((rate) => {
    if (!videoRef.current) return;
    videoRef.current.playbackRate = rate;
    setPlaybackRate(rate);
  }, []);

  const handleVolumeChange = useCallback((value) => {
    if (!videoRef.current) return;
    videoRef.current.volume = value;
    videoRef.current.muted = false;
    setVolume(value);
    setIsMuted(false);
  }, []);

  const toggleMute = useCallback(() => {
    if (!videoRef.current) return;
    videoRef.current.muted = !isMuted;
    setIsMuted(!isMuted);
  }, [isMuted]);

  /** Seek and pause playback. */
  const seekToTime = useCallback((time) => {
    if (!videoRef.current) return;
    videoRef.current.currentTime = time;
    setCurrentTime(time);
    videoRef.current.pause();
    setIsPlaying(false);
  }, []);

  return {
    videoRef,
    currentTime,
    duration,
    isPlaying,
    playbackRate,
    volume,
    isMuted,
    videoUrl,
    setVideoUrl,
    setIsPlaying,
    handleLoadedMetadata,
    handleTimeUpdate,
    handlePlayPause,
    handleSeek,
    handleSkip,
    handlePlaybackRateChange,
    handleVolumeChange,
    toggleMute,
    seekToTime,
  };
}
