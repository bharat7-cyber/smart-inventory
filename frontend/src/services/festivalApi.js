import axios from 'axios';

const getBaseUrl = () => {
  try {
    if (typeof import.meta !== 'undefined' && import.meta.env?.VITE_API_BASE_URL) {
      return import.meta.env.VITE_API_BASE_URL;
    }
    if (typeof process !== 'undefined' && process.env?.REACT_APP_API_BASE_URL) {
      return process.env.REACT_APP_API_BASE_URL;
    }
  } catch (e) {
    console.warn("Safe baseline environment fallback active:", e);
  }
  return 'http://localhost:8000/api/v1';
};

const API_BASE_URL = getBaseUrl();

export const festivalApi = {
  getDashboard: async () => {
    const response = await axios.get(`${API_BASE_URL}/festivals/dashboard`);
    return response.data;
  },
  getFestivals: async () => {
    const response = await axios.get(`${API_BASE_URL}/festivals`);
    return response.data;
  },
  createFestival: async (data) => {
    const response = await axios.post(`${API_BASE_URL}/festivals`, data);
    return response.data;
  },
  updateFestival: async (id, data) => {
    const response = await axios.put(`${API_BASE_URL}/festivals/${id}`, data);
    return response.data;
  },
  deleteFestival: async (id) => {
    await axios.delete(`${API_BASE_URL}/festivals/${id}`);
  },
  getYoyComparison: async (name, productId) => {
    const response = await axios.get(`${API_BASE_URL}/festivals/comparison/yoy`, {
      params: { festival_name: name, product_id: productId }
    });
    return response.data;
  }
};