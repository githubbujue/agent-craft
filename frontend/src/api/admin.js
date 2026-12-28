import axios from 'axios';
import { knowledgeForm } from '../utils/knowledgeLibraries.js';
import { clearAdminSession } from '../utils/accountSecurity.js';

const api = axios.create({
  baseURL: '/api/admin',
  timeout: 30000,
  headers: {
    'Content-Type': 'application/json'
  }
});

// Request interceptor - add admin token
api.interceptors.request.use(
  config => {
    const token = localStorage.getItem('adminToken');
    if (token) {
      config.headers['Authorization'] = `Bearer ${token}`;
    }
    return config;
  },
  error => Promise.reject(error)
);

// Response interceptor
api.interceptors.response.use(
  response => {
    if (response.config.responseType === 'blob') {
      const blob = response.data;
      if (blob?.type?.includes('application/json')) {
        return blob.text().then(text => {
          let message = '下载失败';
          try { message = JSON.parse(text).message || message; } catch { /* non-JSON body */ }
          throw new Error(message);
        });
      }
      return blob;
    }
    if (response.data.code === 200) {
      return response.data;
    }
    return Promise.reject(new Error(response.data.message || 'Request failed'));
  },
  error => {
    // Unauthorized - clear token and redirect to login
    if (error.response?.status === 401) {
      clearAdminSession();
      window.location.href = '/admin/login';
    }
    return Promise.reject(error);
  }
);

export const adminAuthAPI = {
  changePassword: (data) => api.post('/password', data),
  login: (username, password) => {
    const params = new URLSearchParams();
    params.append('username', username);
    params.append('password', password);
    return api.post('/login', params, {
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' }
    });
  }
};

export const userManagementAPI = {
  listUsers: (page = 1, size = 10) =>
    api.get(`/users?page=${page}&size=${size}`),
  updateUserStatus: (userId, status) =>
    api.post(`/users/${userId}/status`, null, {
        params: { status }
    })
};

export const knowledgeManagementAPI = {
  bases: () => api.get('/knowledge/bases', { baseURL: '/api' }),
  createBase: (data) => api.post('/knowledge/bases', data, { baseURL: '/api' }),
  renameBase: (id, data) => api.put(`/knowledge/bases/${id}`, data, { baseURL: '/api' }),
  upload: (file, categoryId, kbId = 1) =>
    api.post('/knowledge/upload', knowledgeForm(file, categoryId, kbId), {
      baseURL: '/api', headers: { 'Content-Type': 'multipart/form-data' }
    }),
  list: (categoryId, kbId = 1) =>
    api.get('/knowledge/list', { baseURL: '/api', params: { categoryId, kbId } }),
  delete: (id) => api.delete(`/knowledge/${id}`, { baseURL: '/api' }),
  view: (id) => api.get(`/knowledge/view/${id}`, { baseURL: '/api' }),
  download: (id) => api.get(`/knowledge/download/${id}`, { baseURL: '/api', responseType: 'blob' }),
  retryParse: (id) => api.post('/knowledge/retry-parse', { id }),
};

export const qaLogAPI = {
  list: (page = 1, size = 10) =>
    api.get(`/logs?page=${page}&size=${size}`),
};

export default api;
