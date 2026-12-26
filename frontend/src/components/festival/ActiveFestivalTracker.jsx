import React from 'react';
import { CheckCircle, Flame, Layers, Award } from 'lucide-react';

export const ActiveFestivalTracker = ({ activeFestival, topMovers = [], slowMovers = [] }) => {
  if (!activeFestival) {
    return (
      <div className="bg-[#161D2A] border border-amber-500/20 text-amber-400/90 p-6 rounded-xl text-center">
        <p className="font-semibold text-base">No Festival Engine Context Globally Active Currently</p>
        <p className="text-xs mt-1 text-gray-400">Real-time depletion optimization metrics default to normal runtime operations profiles.</p>
      </div>
    );
  }

  // Extract the highest velocity item for the summary card if available
  const peakProduct = topMovers.length > 0 ? topMovers[0] : null;

  return (
    <div className="grid grid-cols-1 lg:grid-cols-4 gap-4 mb-6">
      {/* Card 1: Active Context */}
      <div className="bg-[#161D2A] border border-gray-800 p-5 rounded-xl flex flex-col justify-between">
        <div className="flex items-center justify-between">
          <span className="text-xs font-semibold text-gray-400 uppercase tracking-wider">Active Context</span>
          <div className="p-2 bg-emerald-500/10 rounded-lg text-emerald-400">
            <CheckCircle size={16} />
          </div>
        </div>
        <div className="mt-4">
          <h3 className="text-xl font-bold text-white capitalize">{activeFestival.festival_name}</h3>
          <p className="text-xs text-gray-400 mt-1">Window: {activeFestival.start_date} to {activeFestival.end_date}</p>
        </div>
      </div>

      {/* Card 2: Festival Demand Index */}
      <div className="bg-[#161D2A] border border-gray-800 p-5 rounded-xl flex flex-col justify-between">
        <div className="flex items-center justify-between">
          <span className="text-xs font-semibold text-gray-400 uppercase tracking-wider">Peak Demand Velocity</span>
          <div className="p-2 bg-amber-500/10 rounded-lg text-amber-400">
            <Flame size={16} />
          </div>
        </div>
        <div className="mt-4">
          <h3 className="text-xl font-bold text-white">
            {peakProduct ? `${peakProduct.festival_demand_index.toFixed(1)}x` : '1.0x'}
          </h3>
          <p className="text-xs text-gray-400 mt-1">Multiplier over baseline stock</p>
        </div>
      </div>

      {/* Card 3: Monitored Products */}
      <div className="bg-[#161D2A] border border-gray-800 p-5 rounded-xl flex flex-col justify-between">
        <div className="flex items-center justify-between">
          <span className="text-xs font-semibold text-gray-400 uppercase tracking-wider">SKU Core Matrix</span>
          <div className="p-2 bg-blue-500/10 rounded-lg text-blue-400">
            <Layers size={16} />
          </div>
        </div>
        <div className="mt-4">
          <h3 className="text-xl font-bold text-white">{topMovers.length + slowMovers.length} Channels</h3>
          <p className="text-xs text-gray-400 mt-1">Active seasonal vectors tracking</p>
        </div>
      </div>

      {/* Card 4: Top Performer */}
      <div className="bg-[#161D2A] border border-gray-800 p-5 rounded-xl flex flex-col justify-between">
        <div className="flex items-center justify-between">
          <span className="text-xs font-semibold text-gray-400 uppercase tracking-wider">Top Mover SKU</span>
          <div className="p-2 bg-purple-500/10 rounded-lg text-purple-400">
            <Award size={16} />
          </div>
        </div>
        <div className="mt-4">
          <h3 className="text-xl font-bold text-white">
            {peakProduct ? `SKU ${peakProduct.product_id}` : 'None'}
          </h3>
          <p className="text-xs text-gray-400 mt-1">
            {peakProduct ? `${peakProduct.units_depleted} units depleted` : 'No seasonal delta'}
          </p>
        </div>
      </div>

      {/* Live Velocity Table Section */}
      <div className="lg:col-span-4 bg-[#161D2A] border border-gray-800 p-5 rounded-xl mt-2">
        <h4 className="text-xs font-semibold text-gray-400 uppercase tracking-wider mb-3">Live Velocity Real-Time Engine</h4>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs text-gray-300">
            <thead>
              <tr className="border-b border-gray-800 text-gray-500 uppercase font-medium">
                <th className="pb-2">SKU Matrix</th>
                <th className="pb-2">Depleted</th>
                <th className="pb-2">Rate/Day</th>
                <th className="pb-2 text-right">FDI Index</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-800/40">
              {[...topMovers, ...slowMovers].slice(0, 5).map(item => (
                <tr key={item.product_id} className="hover:bg-gray-800/20">
                  <td className="py-2.5 font-medium text-white">Product {item.product_id}</td>
                  <td className="py-2.5 text-gray-400">{item.units_depleted} units</td>
                  <td className="py-2.5 text-blue-400 font-medium">
                    {typeof item.depletion_rate_per_day === 'number' ? item.depletion_rate_per_day.toFixed(1) : item.depletion_rate_per_day}
                  </td>
                  <td className="py-2.5 text-right font-semibold text-emerald-400">
                    {typeof item.festival_demand_index === 'number' ? item.festival_demand_index.toFixed(2) : item.festival_demand_index}x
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