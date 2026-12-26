import { useState, useEffect, useCallback } from 'react';
import { festivalApi } from '../services/festivalApi';

export function useFestivalData() {
  const [dashboardData, setDashboardData] = useState({
    active_festival: null,
    top_movers: [],
    slow_movers: [],
    reminders: []
  });
  const [festivals, setFestivals] = useState([]); // 🚀 Must be initialized to an array to prevent .map() crash
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const fetchData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      // Fetch both endpoints concurrently
      const [dashRes, festRes] = await Promise.all([
        festivalApi.getDashboard(),
        festivalApi.getFestivals()
      ]);

      setDashboardData(dashRes || { active_festival: null, top_movers: [], slow_movers: [], reminders: [] });
      setFestivals(Array.isArray(festRes) ? festRes : []);
    } catch (err) {
      console.error("Error loading festival data structure:", err);
      setError(err.message || "Failed to establish a live connection to the seasonal backend tracking service.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  return {
    dashboardData,
    festivals,
    loading,
    error,
    refresh: fetchData
  };
}