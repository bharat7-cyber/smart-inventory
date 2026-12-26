import React, { useState, useEffect } from 'react';
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, LineChart, Line } from 'recharts';
import { festivalApi } from '../../services/festivalApi';

export const FestivalCharts = ({ activeFestival, topMovers = [] }) => {
  const [yoyData, setYoyData] = useState([]);
  const [selectedProduct, setSelectedProduct] = useState(101);

  useEffect(() => {
    if (activeFestival?.festival_name) {
      festivalApi.getYoyComparison(activeFestival.festival_name, selectedProduct)
        .then(data => setYoyData(Array.isArray(data) ? data : []))
        .catch(err => console.error("Historical baseline fetch error:", err));
    }
  }, [activeFestival, selectedProduct]);

  const chartData = (topMovers || []).map(item => ({
    name: `SKU ${item?.product_id || 'N/A'}`,
    FDI: item?.festival_demand_index ? parseFloat(item.festival_demand_index.toFixed(2)) : 0,
    'Depletion Rate': item?.depletion_rate_per_day ? parseFloat(item.depletion_rate_per_day.toFixed(1)) : 0
  }));

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
      {/* Velocity Matrix Bar Chart */}
      <div className="lg:col-span-2 bg-[#161D2A] border border-gray-800 p-5 rounded-xl">
        <h3 className="text-xs font-semibold text-gray-400 uppercase tracking-wider mb-4">Active Profile Velocity Index</h3>
        <div className="h-64">
          {chartData.length > 0 ? (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" vertical={false} />
                <XAxis dataKey="name" stroke="#64748B" fontSize={11} tickLine={false} />
                <YAxis stroke="#64748B" fontSize={11} tickLine={false} />
                <Tooltip contentStyle={{ backgroundColor: '#0B0F19', borderColor: '#1E293B', borderRadius: '8px' }} />
                <Bar dataKey="FDI" fill="#10b981" radius={[4, 4, 0, 0]} name="FDI Index" />
                <Bar dataKey="Depletion Rate" fill="#3b82f6" radius={[4, 4, 0, 0]} name="Depletion/Day" />
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <div className="flex items-center justify-center h-full text-xs text-gray-500">
              No live tracking data points to render.
            </div>
          )}
        </div>
      </div>

      {/* Historical Year over Year Line Chart */}
      <div className="bg-[#161D2A] border border-gray-800 p-5 rounded-xl">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-xs font-semibold text-gray-400 uppercase tracking-wider">YoY Target Baseline</h3>
          {activeFestival && (
            <select 
              value={selectedProduct} 
              onChange={e => setSelectedProduct(parseInt(e.target.value))} 
              className="bg-[#0B0F19] text-xs border border-gray-800 text-gray-300 rounded p-1 outline-none"
            >
              <option value={101}>SKU 101</option>
              <option value={102}>SKU 102</option>
              <option value={103}>SKU 103</option>
            </select>
          )}
        </div>
        <div className="h-64">
          {yoyData.length > 0 ? (
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={yoyData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" vertical={false} />
                <XAxis dataKey="year" stroke="#64748B" fontSize={11} tickLine={false} />
                <YAxis stroke="#64748B" fontSize={11} tickLine={false} />
                <Tooltip contentStyle={{ backgroundColor: '#0B0F19', borderColor: '#1E293B', borderRadius: '8px' }} />
                <Line type="monotone" dataKey="units_depleted" name="Depleted Units" stroke="#10b981" strokeWidth={2.5} dot={{ r: 4 }} activeDot={{ r: 6 }} />
              </LineChart>
            </ResponsiveContainer>
          ) : (
            <div className="flex items-center justify-center h-full text-xs text-gray-500">
              No historical target baseline data points found.
            </div>
          )}
        </div>
      </div>
    </div>
  );
};