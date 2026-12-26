import React from 'react';
import { useFestivalData } from '../hooks/useFestivalData';
import { ActiveFestivalTracker } from '../components/festival/ActiveFestivalTracker';
import { FestivalCharts } from '../components/festival/FestivalCharts';
import { ReminderPanel } from '../components/festival/ReminderPanel';
import { FestivalList } from '../components/festival/FestivalList';

export default function FestivalDashboard() {
  const { dashboardData, festivals, loading, error, refresh } = useFestivalData();

  if (loading) {
    return (
      <div className="flex justify-center items-center h-screen bg-[#0B0F19]">
        <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-emerald-500"></div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="p-6 bg-[#0B0F19] min-h-screen">
        <div className="bg-red-950/40 border border-red-800 text-red-400 p-4 rounded-xl max-w-7xl mx-auto">
          <p className="font-bold">System Connection Interrupted</p>
          <p className="text-sm">{error}</p>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[#0B0F19] text-gray-100 p-6 space-y-6 max-w-[1600px] mx-auto">
      <header className="flex justify-between items-center border-b border-gray-800/60 pb-5">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white">Festival Depletion Insights</h1>
          <p className="text-sm text-gray-400 mt-0.5">System overview — {new Date().toLocaleDateString('en-US', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })}</p>
        </div>
        <button 
          onClick={refresh} 
          className="px-4 py-2 bg-[#161D2A] border border-gray-800 hover:border-gray-700 rounded-lg font-medium text-xs text-gray-300 transition-all flex items-center gap-2"
        >
          <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 4v5h.582m15.356 2A8.001 8.001 0 1121.253 8H18" /></svg>
          Refresh Data
        </button>
      </header>

      <ActiveFestivalTracker 
        activeFestival={dashboardData?.active_festival}
        topMovers={dashboardData?.top_movers || []}
        slowMovers={dashboardData?.slow_movers || []}
      />

      <FestivalCharts 
        activeFestival={dashboardData?.active_festival}
        topMovers={dashboardData?.top_movers || []}
      />

      <ReminderPanel reminders={dashboardData?.reminders || []} />

      <section className="pt-2">
        <h2 className="text-lg font-semibold text-white mb-4">Pipeline Registry Context</h2>
        <FestivalList festivals={festivals} onRefresh={refresh} />
      </section>
    </div>
  );
}