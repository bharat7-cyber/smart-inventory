import React, { useState } from 'react';
import { festivalApi } from '../../services/festivalApi';

export const FestivalList = ({ festivals, onRefresh }) => {
  const [form, setForm] = useState({ festival_name: '', year: 2026, start_date: '', end_date: '', reminder_days_before: 7, notes: '' });

  const handleSubmit = async (e) => {
    e.preventDefault();
    await festivalApi.createFestival(form);
    onRefresh();
    setForm({ festival_name: '', year: 2026, start_date: '', end_date: '', reminder_days_before: 7, notes: '' });
  };

  const handleDelete = async (id) => {
    if(window.confirm("Purge this operational metadata frame?")) {
      await festivalApi.deleteFestival(id);
      onRefresh();
    }
  };

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
      <div className="bg-[#161D2A] border border-gray-800 p-5 rounded-xl">
        <h3 className="text-xs font-semibold text-gray-400 uppercase tracking-wider mb-4">Register Monitoring Target</h3>
        <form onSubmit={handleSubmit} className="space-y-3 text-xs">
          <div>
            <input type="text" placeholder="Festival Name (e.g., Diwali)" value={form.festival_name} onChange={e => setForm({...form, festival_name: e.target.value})} className="w-full bg-[#0B0F19] border border-gray-800 rounded-lg p-2.5 text-gray-200 placeholder-gray-600 outline-none focus:border-gray-700" required />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <input type="number" placeholder="Year" value={form.year} onChange={e => setForm({...form, year: parseInt(e.target.value)})} className="w-full bg-[#0B0F19] border border-gray-800 rounded-lg p-2.5 text-gray-200 outline-none" required />
            <input type="number" placeholder="Reminder Days Lead" value={form.reminder_days_before} onChange={e => setForm({...form, reminder_days_before: parseInt(e.target.value)})} className="w-full bg-[#0B0F19] border border-gray-800 rounded-lg p-2.5 text-gray-200 outline-none" required />
          </div>
          <div>
            <label className="block text-[10px] text-gray-500 uppercase mb-1">Window Starts</label>
            <input type="date" value={form.start_date} onChange={e => setForm({...form, start_date: e.target.value})} className="w-full bg-[#0B0F19] border border-gray-800 rounded-lg p-2.5 text-gray-300 outline-none" required />
          </div>
          <div>
            <label className="block text-[10px] text-gray-500 uppercase mb-1">Window Concludes</label>
            <input type="date" value={form.end_date} onChange={e => setForm({...form, end_date: e.target.value})} className="w-full bg-[#0B0F19] border border-gray-800 rounded-lg p-2.5 text-gray-300 outline-none" required />
          </div>
          <button type="submit" className="w-full bg-blue-600 hover:bg-blue-700 text-white font-medium py-2.5 rounded-lg transition-all text-xs">
            Commit Target Window
          </button>
        </form>
      </div>

      <div className="lg:col-span-2 bg-[#161D2A] border border-gray-800 p-5 rounded-xl">
        <h3 className="text-xs font-semibold text-gray-400 uppercase tracking-wider mb-4">Pipeline Records System</h3>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-gray-800 text-gray-500 uppercase font-medium">
                <th className="pb-2">Profile Name</th>
                <th className="pb-2">Operational Window</th>
                <th className="pb-2">Engine State</th>
                <th className="pb-2 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-800/40 text-gray-300">
              {festivals.map(f => (
                <tr key={f.id} className="hover:bg-gray-800/10">
                  <td className="py-3 font-semibold text-white">{f.festival_name} ({f.year})</td>
                  <td className="py-3 text-gray-400">{f.start_date} to {f.end_date}</td>
                  <td className="py-3">
                    <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${f.is_active ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20' : 'bg-gray-800 text-gray-500'}`}>
                      {f.is_active ? 'TRACKING LIVE' : 'STAGED'}
                    </span>
                  </td>
                  <td className="py-3 text-right">
                    <button onClick={() => handleDelete(f.id)} className="text-red-400 hover:text-red-300 transition-colors">Purge</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};