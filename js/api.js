/**
 * EdgeVault API Client
 * Connects frontend UI to FastAPI backend endpoints
 */

const EdgeVaultAPI = (function () {
  const BASE_URL = window.location.origin;

  function getToken() {
    return localStorage.getItem('edgevault_token') || '';
  }

  function setToken(token) {
    if (token) {
      localStorage.setItem('edgevault_token', token);
    } else {
      localStorage.removeItem('edgevault_token');
    }
  }

  async function request(endpoint, options = {}) {
    const url = `${BASE_URL}${endpoint}`;
    const headers = {
      'Content-Type': 'application/json',
      ...(options.headers || {})
    };

    const token = getToken();
    if (token) {
      headers['Authorization'] = `Bearer ${token}`;
    }

    try {
      const response = await fetch(url, { ...options, headers });
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({ detail: response.statusText }));
        throw new Error(errorData.detail || `Request failed with status ${response.status}`);
      }
      return await response.json();
    } catch (err) {
      console.warn(`[EdgeVaultAPI] API call to ${endpoint} failed:`, err.message);
      throw err;
    }
  }

  return {
    setToken,
    getToken,

    // Auth
    async login(email, password, role_session) {
      const res = await request('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ email, password, role_session })
      });
      if (res.access_token) setToken(res.access_token);
      return res;
    },

    async register(full_name, employee_id, email, role, password, department = 'Operations') {
      const res = await request('/api/auth/register', {
        method: 'POST',
        body: JSON.stringify({ full_name, employee_id, email, role, password, department })
      });
      if (res.access_token) setToken(res.access_token);
      return res;
    },

    async getMe() {
      return await request('/api/auth/me');
    },

    async changePassword(old_password, new_password) {
      return await request('/api/auth/change-password', {
        method: 'POST',
        body: JSON.stringify({ old_password, new_password })
      });
    },

    // Machines
    async getMachines(filters = {}) {
      const params = new URLSearchParams();
      if (filters.status && filters.status !== 'All') params.append('status', filters.status);
      if (filters.type && filters.type !== 'All') params.append('type', filters.type);
      if (filters.severity && filters.severity !== 'All') params.append('severity', filters.severity);
      if (filters.search) params.append('search', filters.search);
      const q = params.toString() ? `?${params.toString()}` : '';
      return await request(`/api/machines${q}`);
    },

    async getMachineDetail(id) {
      return await request(`/api/machines/${encodeURIComponent(id)}`);
    },

    async createMachine(data) {
      return await request('/api/machines', {
        method: 'POST',
        body: JSON.stringify(data)
      });
    },

    async addMachineReading(id, readingData) {
      return await request(`/api/machines/${encodeURIComponent(id)}/readings`, {
        method: 'POST',
        body: JSON.stringify(readingData)
      });
    },

    async getMachineHistory(id) {
      return await request(`/api/machines/${encodeURIComponent(id)}/history`);
    },

    async deleteMachine(id) {
      return await request(`/api/machines/${encodeURIComponent(id)}`, {
        method: 'DELETE'
      });
    },

    // Storage & Hybrid Cache
    async getCacheStats() {
      return await request('/api/storage/cache/stats');
    },

    async getCacheEntries() {
      return await request('/api/storage/cache/entries');
    },

    async evictCache() {
      return await request('/api/storage/cache/evict', { method: 'POST' });
    },

    async calculateHybridScore(priority, frequency, recency, ttl) {
      return await request('/api/storage/cache/calculate-score', {
        method: 'POST',
        body: JSON.stringify({ priority, frequency, recency, ttl })
      });
    },

    async simulateWalRecovery() {
      return await request('/api/storage/cache/simulate-wal-recovery', { method: 'POST' });
    },

    async demonstrateStorageFlow(machineId = 'PMP-101') {
      return await request(`/api/storage/demonstrate-flow?machine_id=${encodeURIComponent(machineId)}`, {
        method: 'POST'
      });
    },

    async getWalLogs() {
      return await request('/api/storage/wal/logs');
    },

    // Alerts & Manual Issue Reports
    async getAlerts(filters = {}) {
      const params = new URLSearchParams();
      if (filters.severity && filters.severity !== 'All') params.append('severity', filters.severity);
      if (filters.status && filters.status !== 'All') params.append('status', filters.status);
      if (filters.source && filters.source !== 'All') params.append('source', filters.source);
      const q = params.toString() ? `?${params.toString()}` : '';
      return await request(`/api/alerts${q}`);
    },

    async reportUndetectedIssue(data) {
      return await request('/api/alerts/manual-report', {
        method: 'POST',
        body: JSON.stringify(data)
      });
    },

    async acknowledgeAlert(id) {
      return await request(`/api/alerts/${encodeURIComponent(id)}/acknowledge`, {
        method: 'PUT'
      });
    },

    async resolveAlert(id, notes) {
      const q = notes ? `?notes=${encodeURIComponent(notes)}` : '';
      return await request(`/api/alerts/${encodeURIComponent(id)}/resolve${q}`, {
        method: 'PUT'
      });
    },

    async assignAlert(id, engineerName) {
      return await request(`/api/alerts/${encodeURIComponent(id)}/assign?engineer_name=${encodeURIComponent(engineerName)}`, {
        method: 'PUT'
      });
    },

    // Maintenance Work Orders
    async getMaintenanceTasks(filters = {}) {
      const params = new URLSearchParams();
      if (filters.status && filters.status !== 'All') params.append('status_filter', filters.status);
      if (filters.priority && filters.priority !== 'All') params.append('priority', filters.priority);
      const q = params.toString() ? `?${params.toString()}` : '';
      return await request(`/api/maintenance/tasks${q}`);
    },

    async createMaintenanceTask(data) {
      return await request('/api/maintenance/tasks', {
        method: 'POST',
        body: JSON.stringify(data)
      });
    },

    async updateTaskProgress(id, progress, notes) {
      return await request(`/api/maintenance/tasks/${encodeURIComponent(id)}/progress`, {
        method: 'PUT',
        body: JSON.stringify({ progress, notes })
      });
    },

    async completeTask(id) {
      return await request(`/api/maintenance/tasks/${encodeURIComponent(id)}/complete`, {
        method: 'PUT'
      });
    },

    // Machine Learning & Dataset
    async predict(data) {
      return await request('/api/ml/predict', {
        method: 'POST',
        body: JSON.stringify(data)
      });
    },

    async getMLMetrics() {
      return await request('/api/ml/metrics');
    },

    async getMLDataset(params = {}) {
      const q = new URLSearchParams({
        flag: params.flag || 'All',
        page: params.page || 1,
        page_size: params.page_size || 10
      }).toString();
      return await request(`/api/ml/dataset?${q}`);
    },

    // Analytics
    async getAnalyticsSummary() {
      return await request('/api/analytics/dashboard');
    },

    async getHistoricalHealth() {
      return await request('/api/analytics/historical-health');
    },

    // Users
    async getUsers() {
      return await request('/api/users');
    },

    async createUser(data) {
      return await request('/api/users', {
        method: 'POST',
        body: JSON.stringify(data)
      });
    },

    async toggleUserStatus(id) {
      return await request(`/api/users/${id}/status`, {
        method: 'PUT'
      });
    },

    async deleteUser(id) {
      return await request(`/api/users/${id}`, {
        method: 'DELETE'
      });
    }
  };
})();

window.EdgeVaultAPI = EdgeVaultAPI;
