import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  ArrowRightLeft,
  ChartColumn,
  CircleX,
  Clock,
  Crosshair,
  Gamepad2,
  Map as MapIcon,
  Minus,
  MonitorPlay,
  RefreshCw,
  Target,
  Trophy,
} from "lucide-react";
import {
  getAnalyticsDetection,
  getAnalyticsGames,
  getAnalyticsOverview,
  getAnalyticsYouTube,
} from "../api/client";
import StatCard from "../components/analytics/StatCard";
import SectionHeader from "../components/analytics/SectionHeader";
import HorizontalBarChart from "../components/analytics/HorizontalBarChart";

const formatMinutesSeconds = (seconds) =>
  seconds == null ? "--" : `${Math.floor(seconds / 60)}m ${Math.round(seconds % 60)}s`;

const formatSignedSeconds = (seconds) => (seconds == null ? "--" : `${seconds >= 0 ? "+" : ""}${seconds}s`);

export default function Analytics() {
  const queryClient = useQueryClient();

  const { data: overview, isLoading: overviewLoading } = useQuery({
    queryKey: ["analytics", "overview"],
    queryFn: () => getAnalyticsOverview().then((res) => res.data),
  });
  const { data: detection, isLoading: detectionLoading } = useQuery({
    queryKey: ["analytics", "detection"],
    queryFn: () => getAnalyticsDetection().then((res) => res.data),
  });
  const { data: games, isLoading: gamesLoading } = useQuery({
    queryKey: ["analytics", "games"],
    queryFn: () => getAnalyticsGames().then((res) => res.data),
  });
  // `error` is destructured (unused) in the original as well
  // eslint-disable-next-line no-unused-vars
  const { data: youtube, isLoading: youtubeLoading, error: youtubeError } = useQuery({
    queryKey: ["analytics", "youtube"],
    queryFn: () => getAnalyticsYouTube().then((res) => res.data),
  });

  const isLoading = overviewLoading || detectionLoading || gamesLoading || youtubeLoading;

  const handleRefresh = () => {
    queryClient.invalidateQueries({ queryKey: ["analytics"] });
  };

  const totalGames = games?.results ? Object.values(games.results).reduce((sum, n) => sum + n, 0) : 0;
  const winRate =
    totalGames > 0 && games?.results?.victory != null
      ? Math.round((games.results.victory / totalGames) * 100)
      : null;

  if (isLoading) {
    return (
      <div className="max-w-7xl mx-auto px-4 py-8">
        <div className="flex items-center gap-3 mb-8">
          <ChartColumn size={24} className="text-purple-400" />
          <h1 className="text-2xl font-bold text-slate-100">Analytics</h1>
        </div>
        <div className="flex items-center justify-center py-20">
          <RefreshCw size={24} className="text-slate-600 animate-spin" />
          <span className="ml-3 text-slate-500">Loading analytics...</span>
        </div>
      </div>
    );
  }

  return (
    <div className="max-w-7xl mx-auto px-4 py-8">
      <div className="flex items-center justify-between mb-8">
        <div className="flex items-center gap-3">
          <ChartColumn size={24} className="text-purple-400" />
          <h1 className="text-2xl font-bold text-slate-100">Analytics</h1>
        </div>
        <button
          onClick={handleRefresh}
          className="flex items-center gap-2 px-3 py-2 text-sm text-slate-400 hover:text-slate-200 bg-slate-800/60 hover:bg-slate-800 border border-slate-700/60 rounded-lg transition-colors"
        >
          <RefreshCw size={14} />
          Refresh
        </button>
      </div>

      {/* Overview cards */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-8">
        <StatCard
          label="Total Jobs"
          value={overview?.total_jobs}
          icon={Activity}
          sub={overview?.jobs_by_status?.done == null ? undefined : `${overview.jobs_by_status.done} completed`}
          color="purple"
        />
        <StatCard
          label="Total Clips"
          value={overview?.total_clips}
          icon={Gamepad2}
          sub={overview?.clips_done == null ? undefined : `${overview.clips_done} processed`}
          color="blue"
        />
        <StatCard
          label="YouTube Uploads"
          value={overview?.youtube_uploads}
          icon={MonitorPlay}
          sub={youtube?.failed ? `${youtube.failed} failed` : undefined}
          color="red"
        />
        <StatCard
          label="Detection Corrections"
          value={detection?.total_corrections}
          icon={Target}
          sub={detection?.total_feedback == null ? undefined : `${detection.total_feedback} feedback items`}
          color="amber"
        />
      </div>

      {/* Hero / map distribution */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-8">
        <div className="bg-slate-900/60 border border-slate-800/60 rounded-xl p-6">
          <SectionHeader title="Hero Distribution" icon={Crosshair} />
          <HorizontalBarChart
            items={games?.heroes?.map((h) => ({ name: h.hero, count: h.count }))}
            colorClass="bg-purple-500"
            label="name"
          />
        </div>
        <div className="bg-slate-900/60 border border-slate-800/60 rounded-xl p-6">
          <SectionHeader title="Map Distribution" icon={MapIcon} />
          <HorizontalBarChart
            items={games?.maps?.map((m) => ({ name: m.map, count: m.count }))}
            colorClass="bg-blue-500"
            label="name"
          />
        </div>
      </div>

      {/* Game results / detection quality */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-8">
        <div className="bg-slate-900/60 border border-slate-800/60 rounded-xl p-6">
          <SectionHeader title="Game Results" icon={Trophy} />
          <div className="grid grid-cols-3 gap-3 mb-4">
            <StatCard
              label="Victories"
              value={games?.results?.victory ?? 0}
              icon={Trophy}
              sub={winRate == null ? undefined : `${winRate}% win rate`}
              color="green"
            />
            <StatCard label="Defeats" value={games?.results?.defeat ?? 0} icon={CircleX} color="red" />
            <StatCard label="Draws" value={games?.results?.draw ?? 0} icon={Minus} color="slate" />
          </div>
          <div className="mt-3">
            <StatCard
              label="Average Clip Duration"
              value={formatMinutesSeconds(games?.avg_duration_seconds)}
              icon={Clock}
              color="blue"
            />
          </div>
        </div>

        <div className="bg-slate-900/60 border border-slate-800/60 rounded-xl p-6">
          <SectionHeader title="Detection Quality" icon={Target} />
          <div className="grid grid-cols-2 gap-3 mb-4">
            <StatCard
              label="Avg Start Delta"
              value={formatSignedSeconds(detection?.avg_start_delta)}
              color="amber"
              sub="Positive = detected too early"
            />
            <StatCard
              label="Avg End Delta"
              value={formatSignedSeconds(detection?.avg_end_delta)}
              color="amber"
              sub="Positive = ended too early"
            />
          </div>

          {detection?.correction_types && Object.keys(detection.correction_types).length > 0 && (
            <div className="mt-4">
              <div className="text-xs text-slate-500 uppercase tracking-wider mb-2 font-medium">
                Correction Types
              </div>
              <div className="space-y-1.5">
                {Object.entries(detection.correction_types).map(([type, count]) => (
                  <div key={type} className="flex items-center justify-between text-sm">
                    <span className="text-slate-400">{type.replace(/_/g, " ")}</span>
                    <span className="text-slate-300 font-mono">{count}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {detection?.top_misclassifications?.length > 0 && (
            <div className="mt-4">
              <div className="text-xs text-slate-500 uppercase tracking-wider mb-2 font-medium">
                Top Misclassifications
              </div>
              <div className="space-y-1.5">
                {detection.top_misclassifications.map((item, index) => (
                  <div key={index} className="flex items-center justify-between text-sm">
                    <div className="flex items-center gap-1.5 text-slate-400">
                      <span>{item.predicted}</span>
                      <ArrowRightLeft size={12} className="text-slate-600" />
                      <span>{item.corrected}</span>
                    </div>
                    <span className="text-slate-300 font-mono">{item.count}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* YouTube upload stats */}
      <div className="bg-slate-900/60 border border-slate-800/60 rounded-xl p-6">
        <SectionHeader title="YouTube Upload Stats" icon={MonitorPlay} />
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <StatCard label="Total Uploads" value={youtube?.total ?? 0} color="blue" />
          <StatCard label="Successful" value={youtube?.successful ?? 0} color="green" />
          <StatCard label="Failed" value={youtube?.failed ?? 0} color="red" />
          <StatCard label="Pending" value={youtube?.by_status?.pending ?? 0} color="amber" />
        </div>
      </div>
    </div>
  );
}
