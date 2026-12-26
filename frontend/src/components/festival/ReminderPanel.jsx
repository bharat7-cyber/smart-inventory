import React from 'react';

export const ReminderPanel = ({ reminders }) => {
  return (
    <div className="bg-[#161D2A] border border-gray-800 p-5 rounded-xl">
      <h3 className="text-xs font-semibold text-gray-400 uppercase tracking-wider mb-4">Predictive Smart Procurement Projections</h3>
      {reminders.length === 0 ? (
        <p className="text-xs text-gray-500">No upcoming seasonal alerts or stock adjustments detected for the immediate timeframe.</p>
      ) : (
        <div className="space-y-3">
          {reminders.map(rem => (
            <div key={rem.id} className="border border-blue-500/10 bg-blue-500/5 p-4 rounded-xl">
              <div className="flex items-start justify-between">
                <div>
                  <h4 className="font-bold text-blue-400 text-sm">{rem.target_festival_name} — Pipeline Config ({rem.target_year})</h4>
                  <p className="text-xs text-gray-400 mt-1">{rem.message}</p>
                </div>
                <span className="text-[10px] bg-blue-500/20 text-blue-300 font-semibold px-2.5 py-0.5 rounded-full uppercase tracking-wider">
                  Automated Recommendation
                </span>
              </div>
              
              {rem.recommendations && rem.recommendations.length > 0 && (
                <div className="mt-4 pt-3 border-t border-gray-800">
                  <h5 className="text-xs font-semibold text-gray-400 mb-2.5">Suggested Target Safety Buffers</h5>
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                    {rem.recommendations.map((rec, i) => (
                      <div key={i} className="bg-[#0B0F19] border border-gray-800 p-2.5 rounded-lg">
                        <span className="block text-[11px] text-gray-500">Product SKU {rec.product_id}</span>
                        <span className="text-sm font-bold text-emerald-400 mt-0.5 inline-block">+{rec.recommended_stock_increase_pct}% Stock</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
};