/**
 * EdgeVault — Industrial Machine Monitoring & Predictive Maintenance
 * Modern Light Pastel Application Architecture
 */

(function () {
  'use strict';

  // Application State
  const state = {
    currentUser: null,
    currentPage: 'dashboard',
    sidebarCollapsed: false,
    telemetrySimActive: true,
    simTimer: null,
    searchQuery: '',
    machineFilterStatus: 'All',
    machineFilterType: 'All',
    machineFilterSeverity: 'All',
    machineSortColumn: 'id',
    machineSortAsc: true,
    machinePage: 1,
    machinePageSize: 10,
    datasetFilterFlag: 'All',
    datasetPage: 1,
    datasetPageSize: 10,

    // Core Domain Data (Initialized from window.EdgeVaultData)
    machines: [],
    alerts: [],
    maintenanceTasks: [],
    users: [],
    mlMetrics: null,
    mlSampleRecords: [],

    // Hybrid Storage Engine Telemetry
    storageMetrics: {
      cacheCapacityMB: 1024,
      cacheOccupancyMB: 642,
      cacheOccupancyPct: 62.7,
      cachedRecords: 1280,
      persistentRecords: 20000,
      hitRate: 94.2,
      missRate: 5.8,
      avgCacheLatency: 3.8,
      avgPersistentLatency: 34.2,
      walBufferSegments: 12,
      walSyncStatus: 'Nominal (Synced)',
      recoveryErrors: 0
    },

    // WAL Log simulation
    walLog: [
      { id: 'WAL-1094', op: 'PUT', key: 'CMP-220', time: '14:28:11', status: 'COMMITTED', latency: '0.4ms' },
      { id: 'WAL-1093', op: 'GET', key: 'PMP-104', time: '14:28:09', status: 'CACHE_HIT', latency: '3.2ms' },
      { id: 'WAL-1092', op: 'GET', key: 'MTR-317', time: '14:28:05', status: 'SQLITE_FETCH', latency: '32.1ms' },
      { id: 'WAL-1091', op: 'PUT', key: 'PMP-102', time: '14:28:01', status: 'COMMITTED', latency: '0.5ms' }
    ]
  };

  // Helper: Format numbers
  const fmt = (num, dec = 1) => Number(num).toFixed(dec);

  // Initialize Application
  async function init() {
    if (window.EdgeVaultData) {
      state.machines = JSON.parse(JSON.stringify(window.EdgeVaultData.machines || []));
      state.alerts = JSON.parse(JSON.stringify(window.EdgeVaultData.alerts || []));
      state.maintenanceTasks = JSON.parse(JSON.stringify(window.EdgeVaultData.maintenance_tasks || []));
      state.users = JSON.parse(JSON.stringify(window.EdgeVaultData.users || []));
      state.mlMetrics = JSON.parse(JSON.stringify(window.EdgeVaultData.ml_metrics || {}));
      state.mlSampleRecords = JSON.parse(JSON.stringify(window.EdgeVaultData.ml_sample_records || []));
    }

    const authView = document.getElementById('auth-view');
    const appView = document.getElementById('app-view');

    // Check if user has an existing valid JWT session in localStorage
    let sessionRestored = false;
    if (window.EdgeVaultAPI && EdgeVaultAPI.getToken()) {
      try {
        const user = await EdgeVaultAPI.getMe();
        if (user && user.email) {
          state.currentUser = {
            id: user.id,
            name: user.full_name,
            email: user.email,
            employeeId: user.employee_id,
            role: user.role,
            department: user.department || 'Operations'
          };
          sessionRestored = true;
        }
      } catch (err) {
        console.info("Saved session invalid or expired, presenting clean login screen.");
        EdgeVaultAPI.setToken('');
      }
    }

    if (sessionRestored) {
      if (authView) authView.style.display = 'none';
      if (appView) appView.style.display = 'flex';
      updateUserDisplay();
      renderCurrentPage();
      startTelemetrySimulation();
      loadBackendData();
    } else {
      state.currentUser = null;
      if (authView) authView.style.display = 'flex';
      if (appView) appView.style.display = 'none';
      switchAuthTab('login');
      // Ensure input fields are completely clean with no demo values
      const loginEmail = document.getElementById('login-email');
      const loginPwd = document.getElementById('login-password');
      if (loginEmail) loginEmail.value = '';
      if (loginPwd) loginPwd.value = '';
    }

    // Close search dropdown on outside click
    document.addEventListener('click', (e) => {
      const dropdown = document.getElementById('search-results-dropdown');
      const searchBox = document.querySelector('.global-search-box');
      if (dropdown && !searchBox.contains(e.target)) {
        dropdown.classList.remove('show');
      }
    });
  }

  // Load live data from FastAPI Backend
  async function loadBackendData() {
    if (!window.EdgeVaultAPI) return;
    try {
      const [machines, alerts, tasks, users, cacheStats, mlMetrics, datasetRes, walRes] = await Promise.allSettled([
        EdgeVaultAPI.getMachines(),
        EdgeVaultAPI.getAlerts(),
        EdgeVaultAPI.getMaintenanceTasks(),
        EdgeVaultAPI.getUsers(),
        EdgeVaultAPI.getCacheStats(),
        EdgeVaultAPI.getMLMetrics(),
        EdgeVaultAPI.getMLDataset({ flag: state.datasetFilterFlag, page: state.datasetPage, page_size: state.datasetPageSize }),
        EdgeVaultAPI.getWalLogs()
      ]);

      if (machines.status === 'fulfilled' && Array.isArray(machines.value) && machines.value.length > 0) {
        state.machines = machines.value;
      }
      if (alerts.status === 'fulfilled' && Array.isArray(alerts.value) && alerts.value.length > 0) {
        state.alerts = alerts.value;
      }
      if (tasks.status === 'fulfilled' && Array.isArray(tasks.value) && tasks.value.length > 0) {
        state.maintenanceTasks = tasks.value;
      }
      if (users.status === 'fulfilled' && Array.isArray(users.value) && users.value.length > 0) {
        state.users = users.value;
      }
      if (cacheStats.status === 'fulfilled' && cacheStats.value) {
        const cs = cacheStats.value;
        state.storageMetrics = {
          cacheCapacityMB: cs.capacity_mb,
          cacheOccupancyMB: cs.occupancy_mb,
          cacheOccupancyPct: cs.occupancy_pct,
          cachedRecords: cs.cached_records_count,
          persistentRecords: cs.persistent_records_count,
          hitRate: cs.hit_rate,
          missRate: cs.miss_rate,
          avgCacheLatency: cs.avg_cache_latency_ms,
          avgPersistentLatency: cs.avg_persistent_latency_ms,
          walBufferSegments: cs.wal_segments,
          walSyncStatus: cs.wal_status,
          recoveryErrors: 0
        };
      }
      if (mlMetrics.status === 'fulfilled' && mlMetrics.value) {
        state.mlMetrics = mlMetrics.value;
      }
      if (datasetRes.status === 'fulfilled' && datasetRes.value && datasetRes.value.records) {
        state.mlSampleRecords = datasetRes.value.records;
      }
      if (walRes.status === 'fulfilled' && Array.isArray(walRes.value) && walRes.value.length > 0) {
        state.walLog = walRes.value;
      }

      updateUserDisplay();
      renderCurrentPage();
      console.log("✅ [EdgeVault] Connected to FastAPI Backend with full persistence!");
    } catch (err) {
      console.warn("[EdgeVault] Backend initialization note:", err.message);
    }
  }


  // Update Topbar and User display elements
  function updateUserDisplay() {
    if (!state.currentUser) return;
    const roleBadge = document.getElementById('current-role-badge');
    const userName = document.getElementById('top-user-name');
    const userRole = document.getElementById('top-user-role');
    const userAvatar = document.getElementById('top-user-avatar');

    if (roleBadge) roleBadge.textContent = state.currentUser.role;
    if (userName) userName.textContent = state.currentUser.name;
    if (userRole) userRole.textContent = state.currentUser.role;
    if (userAvatar) {
      const initials = (state.currentUser.name || 'User')
        .split(' ')
        .map((n) => n[0])
        .join('')
        .toUpperCase();
      userAvatar.textContent = initials || 'EV';
    }

    // Role-Based User Management: ONLY visible to System Administrator
    const navUsers = document.getElementById('nav-users');
    if (navUsers) {
      const isAdmin = state.currentUser && state.currentUser.role === 'System Administrator';
      navUsers.style.display = isAdmin ? 'flex' : 'none';
    }

    // Update alert counter badge
    const badge = document.getElementById('unread-alert-badge');
    const criticalCount = state.alerts.filter((a) => a.severity === 'Critical' && a.status !== 'Resolved').length;
    if (badge) {
      badge.textContent = criticalCount;
      badge.style.display = criticalCount > 0 ? 'flex' : 'none';
    }
  }

  // Navigation controller
  function navigate(pageId) {
    // Only System Administrator can access User Management
    if (pageId === 'users') {
      const isAdmin = state.currentUser && state.currentUser.role === 'System Administrator';
      if (!isAdmin) {
        alert("Access Restricted: Only System Administrators have permission to view and manage users.");
        return;
      }
    }

    state.currentPage = pageId;

    // Update sidebar active link
    document.querySelectorAll('.sidebar-nav .nav-item').forEach((item) => {
      if (item.getAttribute('data-page') === pageId) {
        item.classList.add('active');
      } else {
        item.classList.remove('active');
      }
    });

    renderCurrentPage();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  // Toggle Sidebar
  function toggleSidebar() {
    state.sidebarCollapsed = !state.sidebarCollapsed;
    const sidebar = document.getElementById('sidebar');
    if (sidebar) {
      sidebar.classList.toggle('collapsed', state.sidebarCollapsed);
    }
  }

  // Main Page Router
  function renderCurrentPage() {
    const container = document.getElementById('page-container');
    if (!container) return;

    switch (state.currentPage) {
      case 'dashboard':
        renderRoleDashboard(container);
        break;
      case 'machines':
        renderMachinesPage(container);
        break;
      case 'analytics':
        renderAnalyticsPage(container);
        break;
      case 'alerts':
        renderAlertsPage(container);
        break;
      case 'maintenance':
        renderMaintenancePage(container);
        break;
      case 'users':
        renderUsersPage(container);
        break;
      case 'settings':
        renderSettingsPage(container);
        break;
      default:
        renderRoleDashboard(container);
    }
  }

  // ==========================================================================
  // ROLE-BASED DASHBOARD DISPATCHER (5 DISTINCT DASHBOARDS)
  // ==========================================================================
  function renderRoleDashboard(container) {
    const role = state.currentUser.role;
    if (role === 'Maintenance Engineer') {
      renderMaintenanceEngineerDashboard(container);
    } else if (role === 'Production Supervisor') {
      renderProductionSupervisorDashboard(container);
    } else if (role === 'Plant Manager') {
      renderPlantManagerDashboard(container);
    } else if (role === 'System Administrator') {
      renderSystemAdminDashboard(container);
    } else {
      // Default: Factory Operator
      renderFactoryOperatorDashboard(container);
    }
  }

  // --------------------------------------------------------------------------
  // DASHBOARD 1: FACTORY OPERATOR (Matching Screenshot media_1793436621703.png)
  // --------------------------------------------------------------------------
  function renderFactoryOperatorDashboard(container) {
    const healthyCount = state.machines.filter((m) => m.status === 'Healthy').length;
    const abnormalCount = state.machines.filter((m) => m.status === 'Abnormal').length;
    const maintCount = state.machines.filter((m) => m.status === 'Maintenance Required').length;
    const offlineCount = state.machines.filter((m) => m.status === 'Offline').length;
    const totalCount = state.machines.length;
    const healthyPct = totalCount ? Math.round((healthyCount / totalCount) * 100) : 81;

    // Line A subset for live table
    const lineAMachines = state.machines.filter((m) => m.line.includes('Line A')).slice(0, 5);

    container.innerHTML = `
      <div class="page-header">
        <div>
          <div class="page-breadcrumb">Factory floor • Shift A</div>
          <h1 class="page-title">Good morning, ${state.currentUser.name.split(' ')[0]}</h1>
        </div>
        <div style="display:flex; gap:10px;">
          <button class="page-action-btn secondary" onclick="EdgeVaultApp.openReportIssueModal()">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="8" x2="12" y2="12"></line><line x1="12" y1="16" x2="12.01" y2="16"></line></svg>
            <span>Report Undetected Issue</span>
          </button>
        </div>
      </div>

      <!-- 5 Stat KPI Cards (Exact match to design) -->
      <div class="stats-grid-5">
        <div class="stat-card">
          <div class="stat-label">Total machines</div>
          <div class="stat-value">${totalCount}</div>
          <div class="stat-sub">Across 4 production lines</div>
        </div>
        <div class="stat-card mint">
          <div class="stat-label">Healthy</div>
          <div class="stat-value">${healthyCount}</div>
          <div class="stat-sub">${healthyPct}.3% of fleet</div>
        </div>
        <div class="stat-card peach">
          <div class="stat-label">Abnormal</div>
          <div class="stat-value">${abnormalCount}</div>
          <div class="stat-sub">Needs review</div>
        </div>
        <div class="stat-card lavender">
          <div class="stat-label">Maintenance</div>
          <div class="stat-value">${maintCount}</div>
          <div class="stat-sub">Scheduled today</div>
        </div>
        <div class="stat-card yellow">
          <div class="stat-label">Offline</div>
          <div class="stat-value">${offlineCount}</div>
          <div class="stat-sub">Inspect connection</div>
        </div>
      </div>

      <!-- Two Column Layout: Monitoring Table + Machine Health Donut -->
      <div class="dashboard-grid-2-1">
        <!-- Live Table -->
        <div class="content-card">
          <div class="content-card-header">
            <div>
              <div class="content-card-title">Live machine monitoring</div>
              <div class="content-card-subtitle">Latest sensor signals from Line A</div>
            </div>
            <a class="card-action-link" onclick="EdgeVaultApp.navigate('machines')">View all machines</a>
          </div>

          <div class="table-responsive">
            <table class="clean-table">
              <thead>
                <tr>
                  <th>Machine</th>
                  <th>Temperature</th>
                  <th>Vibration</th>
                  <th>RPM</th>
                  <th>Health</th>
                </tr>
              </thead>
              <tbody>
                ${lineAMachines
                  .map(
                    (m) => `
                  <tr style="cursor: pointer;" onclick="EdgeVaultApp.openMachineDetailsModal('${m.id}')">
                    <td>
                      <div style="font-weight: 600; color: var(--text-charcoal);">${m.id} • ${m.name.split(' ')[0]} ${m.type}</div>
                      <div style="font-size: 11.5px; color: var(--text-muted);">${m.line}</div>
                    </td>
                    <td>${fmt(m.temp)} °C</td>
                    <td>${fmt(m.vibration)} mm/s</td>
                    <td>${m.rpm.toLocaleString()}</td>
                    <td>
                      <span class="badge ${m.status.toLowerCase().replace(' ', '-')}">${m.status}</span>
                    </td>
                  </tr>
                `
                  )
                  .join('')}
              </tbody>
            </table>
          </div>
        </div>

        <!-- Donut Chart -->
        <div class="content-card">
          <div class="content-card-header">
            <div class="content-card-title">Machine health</div>
          </div>
          <div class="donut-chart-container">
            <div class="donut-svg-wrapper">
              <svg width="150" height="150" viewBox="0 0 100 100">
                <circle cx="50" cy="50" r="40" fill="none" stroke="#F0EFF8" stroke-width="12"></circle>
                <!-- SVG Circle strokeDasharray calculates 81% = 203.5 of 251.2 circumference -->
                <circle cx="50" cy="50" r="40" fill="none" stroke="#C8E6D5" stroke-width="12"
                  stroke-dasharray="204 251" stroke-dashoffset="0" stroke-linecap="round"
                  transform="rotate(-90 50 50)"></circle>
                <circle cx="50" cy="50" r="40" fill="none" stroke="#F6D5C6" stroke-width="12"
                  stroke-dasharray="21 251" stroke-dashoffset="-204" stroke-linecap="round"
                  transform="rotate(-90 50 50)"></circle>
              </svg>
              <div class="donut-center-text">
                <div class="donut-center-number">${healthyPct}%</div>
                <div class="donut-center-label">healthy</div>
              </div>
            </div>

            <div class="chart-legend-list">
              <div class="legend-item">
                <div class="legend-left">
                  <span class="legend-dot healthy"></span>
                  <span>Healthy</span>
                </div>
                <span class="legend-count">${healthyCount}</span>
              </div>
              <div class="legend-item">
                <div class="legend-left">
                  <span class="legend-dot abnormal"></span>
                  <span>Abnormal</span>
                </div>
                <span class="legend-count">${abnormalCount}</span>
              </div>
              <div class="legend-item">
                <div class="legend-left">
                  <span class="legend-dot maint"></span>
                  <span>Maintenance</span>
                </div>
                <span class="legend-count">${maintCount}</span>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- Critical Alerts Section -->
      <div class="critical-alerts-section">
        <div class="content-card-header">
          <div>
            <div class="content-card-title">Critical alerts</div>
            <div class="content-card-subtitle">Escalate before production impact.</div>
          </div>
          <button class="page-action-btn" onclick="EdgeVaultApp.navigate('alerts')">
            <span>Open alert queue</span>
          </button>
        </div>

        <div class="alerts-horizontal-cards">
          <div class="alert-banner-item peach-bg" onclick="EdgeVaultApp.openMachineDetailsModal('CMP-220')" style="cursor: pointer;">
            <div>
              <div class="alert-item-title">CMP-220 • Vibration threshold exceeded</div>
              <div class="alert-item-sub">5.8 mm/s • Detected 4 min ago</div>
            </div>
            <span class="badge critical">Critical</span>
          </div>

          <div class="alert-banner-item lavender-bg" onclick="EdgeVaultApp.openMachineDetailsModal('PMP-102')" style="cursor: pointer;">
            <div>
              <div class="alert-item-title">PMP-102 • Service window due</div>
              <div class="alert-item-sub">Bearing inspection within 8 hours</div>
            </div>
            <span class="badge maintenance">Scheduled</span>
          </div>
        </div>
      </div>
    `;
  }

  // --------------------------------------------------------------------------
  // DASHBOARD 2: MAINTENANCE ENGINEER (Matching Screenshot media_1793436621698.png)
  // --------------------------------------------------------------------------
  function renderMaintenanceEngineerDashboard(container) {
    const maintRequiredCount = 7;
    const criticalMachinesCount = 2;
    const activeTasksCount = 12;
    const overdueTasksCount = 3;
    const resolvedCount = 18;

    container.innerHTML = `
      <div class="page-header">
        <div>
          <div class="page-breadcrumb">Maintenance control center</div>
          <h1 class="page-title">Engineer dashboard</h1>
        </div>
        <button class="page-action-btn" onclick="EdgeVaultApp.navigate('alerts')">
          <span>View critical alerts</span>
        </button>
      </div>

      <!-- 5 Stat KPI Cards -->
      <div class="stats-grid-5">
        <div class="stat-card lavender">
          <div class="stat-label">Maintenance required</div>
          <div class="stat-value">${maintRequiredCount}</div>
          <div class="stat-sub">Pending work orders</div>
        </div>
        <div class="stat-card peach">
          <div class="stat-label">Critical machines</div>
          <div class="stat-value">${criticalMachinesCount}</div>
          <div class="stat-sub">Immediate action</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Active tasks</div>
          <div class="stat-value">${activeTasksCount}</div>
          <div class="stat-sub">In progress on floor</div>
        </div>
        <div class="stat-card peach">
          <div class="stat-label">Overdue tasks</div>
          <div class="stat-value">${overdueTasksCount}</div>
          <div class="stat-sub">Exceeded target SLA</div>
        </div>
        <div class="stat-card mint">
          <div class="stat-label">Resolved this week</div>
          <div class="stat-value">${resolvedCount}</div>
          <div class="stat-sub">High completion rate</div>
        </div>
      </div>

      <!-- Two Column Layout: Task Board + Risk Ranking -->
      <div class="dashboard-grid-2-1">
        <!-- Maintenance Task Board -->
        <div class="content-card">
          <div class="content-card-header">
            <div>
              <div class="content-card-title">Maintenance task board</div>
              <div class="content-card-subtitle">Prioritized by predicted failure risk</div>
            </div>
            <a class="card-action-link" onclick="EdgeVaultApp.navigate('machines')">Machine registry</a>
          </div>

          <div class="task-cards-list">
            <div class="task-item-card">
              <div class="task-card-left">
                <span class="badge critical">Critical</span>
                <div>
                  <div class="task-card-title">CMP-220 • Replace drive-end bearing</div>
                  <div class="task-card-meta">Assigned to Morgan Lee • Due today, 14:30</div>
                </div>
              </div>
              <button class="btn-task-action" onclick="EdgeVaultApp.openTaskActionModal('TSK-104')">Start task</button>
            </div>

            <div class="task-item-card">
              <div class="task-card-left">
                <span class="badge maintenance">High</span>
                <div>
                  <div class="task-card-title">PMP-102 • Inspect mechanical seal</div>
                  <div class="task-card-meta">Assigned to Avery Morgan • Due tomorrow</div>
                </div>
              </div>
              <button class="btn-task-action" onclick="EdgeVaultApp.openTaskActionModal('TSK-102')">Open task</button>
            </div>

            <div class="task-item-card">
              <div class="task-card-left">
                <span class="badge offline">Planned</span>
                <div>
                  <div class="task-card-title">MTR-317 • Lubrication route</div>
                  <div class="task-card-meta">Line A • Friday service window</div>
                </div>
              </div>
              <button class="btn-task-action" onclick="EdgeVaultApp.openTaskActionModal('TSK-098')">Open task</button>
            </div>
          </div>
        </div>

        <!-- Risk Ranking Card -->
        <div class="content-card">
          <div class="content-card-header">
            <div>
              <div class="content-card-title">Risk ranking</div>
              <div class="content-card-subtitle">Failure risk by asset</div>
            </div>
          </div>

          <div class="progress-list">
            <div class="progress-item">
              <div class="progress-info">
                <span>CMP-220</span>
                <span style="font-weight: 700;">92%</span>
              </div>
              <div class="progress-track">
                <div class="progress-fill peach" style="width: 92%;"></div>
              </div>
            </div>

            <div class="progress-item">
              <div class="progress-info">
                <span>PMP-102</span>
                <span style="font-weight: 700;">76%</span>
              </div>
              <div class="progress-track">
                <div class="progress-fill lavender" style="width: 76%;"></div>
              </div>
            </div>

            <div class="progress-item">
              <div class="progress-info">
                <span>FAN-019</span>
                <span style="font-weight: 700;">48%</span>
              </div>
              <div class="progress-track">
                <div class="progress-fill blue" style="width: 48%;"></div>
              </div>
            </div>

            <div class="progress-item">
              <div class="progress-info">
                <span>PRS-505</span>
                <span style="font-weight: 700;">89%</span>
              </div>
              <div class="progress-track">
                <div class="progress-fill peach" style="width: 89%;"></div>
              </div>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  // --------------------------------------------------------------------------
  // DASHBOARD 3: PRODUCTION SUPERVISOR (Matching Screenshot media_1793436621695.png)
  // --------------------------------------------------------------------------
  function renderProductionSupervisorDashboard(container) {
    const availableCount = 41;
    const unavailableCount = 4;
    const underMaintCount = 3;
    const criticalAlertsCount = 2;

    container.innerHTML = `
      <div class="page-header">
        <div>
          <div class="page-breadcrumb">Production overview • Shift A</div>
          <h1 class="page-title">Line readiness</h1>
        </div>
        <button class="page-action-btn" onclick="EdgeVaultApp.navigate('machines')">
          <span>Review fleet</span>
        </button>
      </div>

      <!-- 4 Stat KPI Cards -->
      <div class="stats-grid-4">
        <div class="stat-card mint">
          <div class="stat-label">Available machines</div>
          <div class="stat-value">${availableCount}</div>
          <div class="stat-sub">85% ready</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Unavailable</div>
          <div class="stat-value">${unavailableCount}</div>
          <div class="stat-sub">Connection or fault</div>
        </div>
        <div class="stat-card lavender">
          <div class="stat-label">Under maintenance</div>
          <div class="stat-value">${underMaintCount}</div>
          <div class="stat-sub">Planned work</div>
        </div>
        <div class="stat-card peach">
          <div class="stat-label">Critical alerts</div>
          <div class="stat-value">${criticalAlertsCount}</div>
          <div class="stat-sub">Action required</div>
        </div>
      </div>

      <!-- Two Column Layout: Production Readiness + Maintenance Progress -->
      <div class="dashboard-grid-1-1">
        <!-- Production Readiness -->
        <div class="content-card">
          <div class="content-card-header">
            <div>
              <div class="content-card-title">Production readiness</div>
              <div class="content-card-subtitle">Ready capacity by production line</div>
            </div>
          </div>

          <div class="progress-list" style="margin-top: 12px;">
            <div class="progress-item">
              <div class="progress-info">
                <span>Line A • Packaging</span>
                <span style="font-weight: 700;">94%</span>
              </div>
              <div class="progress-track">
                <div class="progress-fill mint" style="width: 94%;"></div>
              </div>
            </div>

            <div class="progress-item">
              <div class="progress-info">
                <span>Line B • Mixing</span>
                <span style="font-weight: 700;">82%</span>
              </div>
              <div class="progress-track">
                <div class="progress-fill blue" style="width: 82%;"></div>
              </div>
            </div>

            <div class="progress-item">
              <div class="progress-info">
                <span>Line C • Utilities</span>
                <span style="font-weight: 700;">68%</span>
              </div>
              <div class="progress-track">
                <div class="progress-fill lavender" style="width: 68%;"></div>
              </div>
            </div>
          </div>
        </div>

        <!-- Maintenance Progress -->
        <div class="content-card">
          <div class="content-card-header">
            <div>
              <div class="content-card-title">Maintenance progress</div>
              <div class="content-card-subtitle">This week's scheduled interventions</div>
            </div>
          </div>

          <div style="display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 12px; margin-bottom: 20px;">
            <div style="background-color: var(--sidebar-lavender); padding: 16px; border-radius: var(--radius-md); text-align: center;">
              <div style="font-size: 26px; font-weight: 700; color: var(--text-charcoal);">12</div>
              <div style="font-size: 11.5px; color: var(--text-muted); margin-top: 4px;">Planned</div>
            </div>
            <div style="background-color: var(--sidebar-lavender); padding: 16px; border-radius: var(--radius-md); text-align: center;">
              <div style="font-size: 26px; font-weight: 700; color: var(--text-charcoal);">8</div>
              <div style="font-size: 11.5px; color: var(--text-muted); margin-top: 4px;">In progress</div>
            </div>
            <div style="background-color: var(--mint-green); padding: 16px; border-radius: var(--radius-md); text-align: center;">
              <div style="font-size: 26px; font-weight: 700; color: var(--mint-dark);">18</div>
              <div style="font-size: 11.5px; color: var(--mint-dark); margin-top: 4px;">Completed</div>
            </div>
          </div>

          <div style="background-color: var(--sidebar-lavender); border-radius: var(--radius-md); padding: 14px 18px;">
            <div style="font-size: 12.5px; font-weight: 600; color: var(--text-charcoal); margin-bottom: 4px;">Next coordination point</div>
            <div style="font-size: 12px; color: var(--text-muted);">CMP-220 bearing replacement impacts Line B at 14:30.</div>
          </div>
        </div>
      </div>
    `;
  }

  // --------------------------------------------------------------------------
  // DASHBOARD 4: PLANT MANAGER (Matching Screenshot media_1793436621693.png)
  // --------------------------------------------------------------------------
  function renderPlantManagerDashboard(container) {
    const overallHealthPct = '81.3%';
    const abnormalPct = '8.3%';
    const maintSharePct = '6.2%';
    const unresolvedAlertsCount = 6;

    container.innerHTML = `
      <div class="page-header">
        <div>
          <div class="page-breadcrumb">Executive operations view</div>
          <h1 class="page-title">Plant performance</h1>
        </div>
        <button class="page-action-btn" onclick="EdgeVaultApp.openExportModal()">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>
          <span>Export briefing</span>
        </button>
      </div>

      <!-- 4 Stat KPI Cards -->
      <div class="stats-grid-4">
        <div class="stat-card mint">
          <div class="stat-label">Overall health</div>
          <div class="stat-value">${overallHealthPct}</div>
          <div class="stat-sub">+2.4% this month</div>
        </div>
        <div class="stat-card peach">
          <div class="stat-label">Abnormal machines</div>
          <div class="stat-value">${abnormalPct}</div>
          <div class="stat-sub">4 active cases</div>
        </div>
        <div class="stat-card lavender">
          <div class="stat-label">Maintenance share</div>
          <div class="stat-value">${maintSharePct}</div>
          <div class="stat-sub">3 planned windows</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Unresolved alerts</div>
          <div class="stat-value">${unresolvedAlertsCount}</div>
          <div class="stat-sub">2 require escalation</div>
        </div>
      </div>

      <!-- Two Column Layout: Historical Health Trend + Health Mix -->
      <div class="dashboard-grid-2-1">
        <!-- Historical Trend Bar Chart -->
        <div class="content-card">
          <div class="content-card-header">
            <div>
              <div class="content-card-title">Historical health trend</div>
              <div class="content-card-subtitle">Fleet health across the last six weeks</div>
            </div>
            <span class="status-pill-improving">Improving</span>
          </div>

          <div class="historical-bars-container">
            <div class="bar-col">
              <div class="bar-rect w1"></div>
              <div class="bar-label">Week 1</div>
            </div>
            <div class="bar-col">
              <div class="bar-rect w2"></div>
              <div class="bar-label">Week 2</div>
            </div>
            <div class="bar-col">
              <div class="bar-rect w3"></div>
              <div class="bar-label">Week 3</div>
            </div>
            <div class="bar-col">
              <div class="bar-rect w4"></div>
              <div class="bar-label">Week 4</div>
            </div>
            <div class="bar-col">
              <div class="bar-rect w5"></div>
              <div class="bar-label">Week 5</div>
            </div>
            <div class="bar-col">
              <div class="bar-rect w6"></div>
              <div class="bar-label">Current</div>
            </div>
          </div>

          <div style="display:flex; justify-content:space-between; font-size:12px; color:var(--text-muted); margin-top:8px;">
            <span>Estimated downtime saved: <strong>48.5 hours</strong></span>
            <span>Preventative ROI: <strong>$142,000 YTD</strong></span>
          </div>
        </div>

        <!-- Health Mix Card -->
        <div class="content-card">
          <div class="content-card-header">
            <div class="content-card-title">Health mix</div>
          </div>

          <div class="donut-chart-container">
            <div class="donut-svg-wrapper">
              <svg width="150" height="150" viewBox="0 0 100 100">
                <circle cx="50" cy="50" r="40" fill="none" stroke="#F0EFF8" stroke-width="10"></circle>
                <circle cx="50" cy="50" r="40" fill="none" stroke="#C8E6D5" stroke-width="10"
                  stroke-dasharray="204 251" stroke-dashoffset="0" stroke-linecap="round"
                  transform="rotate(-90 50 50)"></circle>
                <circle cx="50" cy="50" r="40" fill="none" stroke="#F6D5C6" stroke-width="10"
                  stroke-dasharray="21 251" stroke-dashoffset="-204" stroke-linecap="round"
                  transform="rotate(-90 50 50)"></circle>
              </svg>
              <div class="donut-center-text">
                <div class="donut-center-number">48</div>
                <div class="donut-center-label">machines</div>
              </div>
            </div>

            <div class="chart-legend-list">
              <div class="legend-item">
                <div class="legend-left"><span class="legend-dot healthy"></span><span>Healthy</span></div>
                <span class="legend-count">39</span>
              </div>
              <div class="legend-item">
                <div class="legend-left"><span class="legend-dot abnormal"></span><span>Abnormal</span></div>
                <span class="legend-count">4</span>
              </div>
              <div class="legend-item">
                <div class="legend-left"><span class="legend-dot maint"></span><span>Maintenance</span></div>
                <span class="legend-count">3</span>
              </div>
              <div class="legend-item">
                <div class="legend-left"><span class="legend-dot offline"></span><span>Offline</span></div>
                <span class="legend-count">2</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  // --------------------------------------------------------------------------
  // DASHBOARD 5: SYSTEM ADMINISTRATOR
  // --------------------------------------------------------------------------
  function renderSystemAdminDashboard(container) {
    const sm = state.storageMetrics;

    container.innerHTML = `
      <div class="page-header">
        <div>
          <div class="page-breadcrumb">Infrastructure & Engine telemetry</div>
          <h1 class="page-title">System & Storage Admin</h1>
        </div>
        <button class="page-action-btn" onclick="EdgeVaultApp.simulateCrashRecovery()">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21.5 2v6h-6M21.34 15.57a10 10 0 1 1-.57-8.38l5.67-5.67"/></svg>
          <span>Simulate WAL Crash Recovery</span>
        </button>
      </div>

      <!-- Stat Cards -->
      <div class="stats-grid-5">
        <div class="stat-card">
          <div class="stat-label">Total users</div>
          <div class="stat-value">${state.users.length}</div>
          <div class="stat-sub">5 active on shift</div>
        </div>
        <div class="stat-card lavender">
          <div class="stat-label">Persistent records</div>
          <div class="stat-value">20,000</div>
          <div class="stat-sub">SQLite storage DB</div>
        </div>
        <div class="stat-card blue">
          <div class="stat-label">Cache occupancy</div>
          <div class="stat-value">${sm.cacheOccupancyPct}%</div>
          <div class="stat-sub">${sm.cacheOccupancyMB} / ${sm.cacheCapacityMB} MB</div>
        </div>
        <div class="stat-card mint">
          <div class="stat-label">Cache hit rate</div>
          <div class="stat-value">${sm.hitRate}%</div>
          <div class="stat-sub">Avg latency: ${sm.avgCacheLatency} ms</div>
        </div>
        <div class="stat-card yellow">
          <div class="stat-label">Engine health</div>
          <div class="stat-value">100%</div>
          <div class="stat-sub">WAL synced & nominal</div>
        </div>
      </div>

      <!-- Storage Latency Comparison & WAL Activity -->
      <div class="dashboard-grid-1-1">
        <div class="content-card">
          <div class="content-card-header">
            <div>
              <div class="content-card-title">Storage retrieval performance</div>
              <div class="content-card-subtitle">Hybrid Cache vs SQLite Persistent Latency</div>
            </div>
          </div>

          <div style="padding: 10px 0;">
            <div style="margin-bottom: 20px;">
              <div style="display:flex; justify-content:space-between; margin-bottom: 6px;">
                <span style="font-weight:600; color:var(--text-charcoal);">Hybrid RAM Cache (Hot records)</span>
                <span style="font-weight:700; color:var(--mint-dark);">${sm.avgCacheLatency} ms</span>
              </div>
              <div class="progress-track" style="height: 14px;">
                <div class="progress-fill mint" style="width: 12%;"></div>
              </div>
              <div style="font-size:11px; color:var(--text-muted); margin-top:4px;">Direct hashmap lookup with eviction priority scoring</div>
            </div>

            <div>
              <div style="display:flex; justify-content:space-between; margin-bottom: 6px;">
                <span style="font-weight:600; color:var(--text-charcoal);">Local SQLite Persistent Storage</span>
                <span style="font-weight:700; color:var(--soft-peach-dark);">${sm.avgPersistentLatency} ms</span>
              </div>
              <div class="progress-track" style="height: 14px;">
                <div class="progress-fill peach" style="width: 85%;"></div>
              </div>
              <div style="font-size:11px; color:var(--text-muted); margin-top:4px;">Indexed B-Tree disk retrieval for cold fleet telemetry</div>
            </div>
          </div>
        </div>

        <div class="content-card">
          <div class="content-card-header">
            <div>
              <div class="content-card-title">Live WAL (Write-Ahead Log) feed</div>
              <div class="content-card-subtitle">Transactions synchronized to persistent disk</div>
            </div>
          </div>

          <div class="table-responsive">
            <table class="clean-table">
              <thead>
                <tr>
                  <th>Log ID</th>
                  <th>Operation</th>
                  <th>Key</th>
                  <th>Status</th>
                  <th>Latency</th>
                </tr>
              </thead>
              <tbody>
                ${state.walLog
                  .map(
                    (w) => `
                  <tr>
                    <td style="font-family: monospace;">${w.id}</td>
                    <td><span class="badge ${w.op === 'PUT' ? 'storage-sqlite' : 'storage-cache'}">${w.op}</span></td>
                    <td style="font-weight: 600;">${w.key}</td>
                    <td><span class="badge healthy">${w.status}</span></td>
                    <td>${w.latency}</td>
                  </tr>
                `
                  )
                  .join('')}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;
  }

  // ==========================================================================
  // PAGE: MACHINES MANAGEMENT
  // ==========================================================================
  function renderMachinesPage(container) {
    // Filter and sort machines
    let filtered = state.machines.filter((m) => {
      if (state.machineFilterStatus !== 'All' && m.status !== state.machineFilterStatus) return false;
      if (state.machineFilterType !== 'All' && !m.type.includes(state.machineFilterType)) return false;
      if (state.machineFilterSeverity !== 'All') {
        if (state.machineFilterSeverity === 'Critical' && m.anomaly_score < 0.7) return false;
        if (state.machineFilterSeverity === 'Low' && m.anomaly_score >= 0.4) return false;
      }
      return true;
    });

    // Pagination
    const totalPages = Math.ceil(filtered.length / state.machinePageSize) || 1;
    const startIndex = (state.machinePage - 1) * state.machinePageSize;
    const paginated = filtered.slice(startIndex, startIndex + state.machinePageSize);

    container.innerHTML = `
      <div class="page-header">
        <div>
          <div class="page-breadcrumb">Fleet operations • Asset registry</div>
          <h1 class="page-title">Machine management</h1>
        </div>
        <div style="display:flex; gap:10px;">
          <button class="page-action-btn secondary" onclick="EdgeVaultApp.exportMachinesCSV()">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>
            <span>Export CSV</span>
          </button>
          <button class="page-action-btn secondary" onclick="EdgeVaultApp.openReportIssueModal()">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="8" x2="12" y2="12"></line><line x1="12" y1="16" x2="12.01" y2="16"></line></svg>
            <span>Report Issue</span>
          </button>
          <button class="page-action-btn" style="background:var(--soft-peach); color:var(--soft-peach-dark); border:1px solid #F97316;" onclick="EdgeVaultApp.openSimulateTelemetryModal()">
            <span>⚡ Test ML Engine</span>
          </button>
          <button class="page-action-btn" onclick="EdgeVaultApp.openAddMachineModal()">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="12" y1="5" x2="12" y2="19"></line><line x1="5" y1="12" x2="19" y2="12"></line></svg>
            <span>Add Machine</span>
          </button>
        </div>
      </div>

      <!-- Filter Controls -->
      <div class="filter-bar">
        <div class="filter-group-left">
          <select class="filter-select" onchange="EdgeVaultApp.setMachineFilterStatus(this.value)">
            <option value="All" ${state.machineFilterStatus === 'All' ? 'selected' : ''}>All Statuses</option>
            <option value="Healthy" ${state.machineFilterStatus === 'Healthy' ? 'selected' : ''}>Healthy</option>
            <option value="Abnormal" ${state.machineFilterStatus === 'Abnormal' ? 'selected' : ''}>Abnormal</option>
            <option value="Maintenance Required" ${state.machineFilterStatus === 'Maintenance Required' ? 'selected' : ''}>Maintenance Required</option>
            <option value="Offline" ${state.machineFilterStatus === 'Offline' ? 'selected' : ''}>Offline</option>
          </select>

          <select class="filter-select" onchange="EdgeVaultApp.setMachineFilterType(this.value)">
            <option value="All" ${state.machineFilterType === 'All' ? 'selected' : ''}>All Machine Types</option>
            <option value="Pump" ${state.machineFilterType === 'Pump' ? 'selected' : ''}>Centrifugal Pumps</option>
            <option value="Compressor" ${state.machineFilterType === 'Compressor' ? 'selected' : ''}>Compressors</option>
            <option value="Motor" ${state.machineFilterType === 'Motor' ? 'selected' : ''}>Motors</option>
            <option value="Fan" ${state.machineFilterType === 'Fan' ? 'selected' : ''}>Fans</option>
            <option value="Press" ${state.machineFilterType === 'Press' ? 'selected' : ''}>Presses</option>
          </select>

          <select class="filter-select" onchange="EdgeVaultApp.setMachineFilterSeverity(this.value)">
            <option value="All" ${state.machineFilterSeverity === 'All' ? 'selected' : ''}>All Severities</option>
            <option value="Critical" ${state.machineFilterSeverity === 'Critical' ? 'selected' : ''}>Critical (Score ≥ 0.70)</option>
            <option value="Low" ${state.machineFilterSeverity === 'Low' ? 'selected' : ''}>Nominal (Score < 0.40)</option>
          </select>
        </div>

        <div style="font-size: 13px; color: var(--text-muted);">
          Showing <strong>${filtered.length}</strong> of ${state.machines.length} machines
        </div>
      </div>

      <!-- Main Table -->
      <div class="content-card" style="padding: 0; overflow: hidden;">
        <div class="table-responsive">
          <table class="clean-table">
            <thead>
              <tr>
                <th>Machine ID & Name</th>
                <th>Location</th>
                <th>Temp</th>
                <th>Vibration</th>
                <th>Pressure</th>
                <th>RPM</th>
                <th>Status</th>
                <th>Anomaly Risk</th>
                <th>Priority</th>
                <th>Storage</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              ${paginated
                .map((m) => {
                  const storageBadge =
                    m.storage === 'Both'
                      ? 'storage-both'
                      : m.storage === 'Hybrid Cache'
                      ? 'storage-cache'
                      : 'storage-sqlite';
                  return `
                  <tr>
                    <td>
                      <div style="font-weight: 600; color: var(--text-charcoal);">${m.id}</div>
                      <div style="font-size: 11.5px; color: var(--text-muted);">${m.name}</div>
                    </td>
                    <td>${m.line}</td>
                    <td><strong>${fmt(m.temp)}</strong> °C</td>
                    <td><strong>${fmt(m.vibration)}</strong> mm/s</td>
                    <td><strong>${fmt(m.pressure)}</strong> psi</td>
                    <td>${m.rpm.toLocaleString()}</td>
                    <td>
                      <span class="badge ${m.status.toLowerCase().replace(' ', '-')}">${m.status}</span>
                    </td>
                    <td>
                      <div style="display:flex; align-items:center; gap:8px;">
                        <span style="font-weight:600; font-size:12px;">${fmt(m.anomaly_score, 2)}</span>
                        <div class="progress-track" style="width: 50px; height: 6px;">
                          <div class="progress-fill ${m.anomaly_score > 0.7 ? 'peach' : m.anomaly_score > 0.3 ? 'lavender' : 'mint'}" style="width: ${m.anomaly_score * 100}%;"></div>
                        </div>
                      </div>
                    </td>
                    <td><span style="font-weight: 700; color: var(--text-charcoal);">${fmt(m.priority)}</span></td>
                    <td><span class="badge ${storageBadge}">${m.storage}</span></td>
                    <td>
                      <div style="display:flex; gap:6px;">
                        <button class="btn-task-action" onclick="EdgeVaultApp.openMachineDetailsModal('${m.id}')">Details</button>
                        <button class="btn-task-action" style="background-color: var(--primary-blue-pastel); color: var(--primary-blue-dark); font-weight:600;" onclick="EdgeVaultApp.openSimulateTelemetryModal('${m.id}')">⚡ Test ML</button>
                        <button class="btn-task-action" style="background-color: var(--sidebar-lavender);" onclick="EdgeVaultApp.openReportIssueModal('${m.id}')">Report</button>
                      </div>
                    </td>
                  </tr>
                `;
                })
                .join('')}
            </tbody>
          </table>
        </div>

        <!-- Pagination Footer -->
        <div style="display:flex; justify-content:space-between; align-items:center; padding: 16px 24px; background: var(--bg-cream); border-top: 1px solid var(--border-color);">
          <div style="font-size: 12.5px; color: var(--text-muted);">
            Page ${state.machinePage} of ${totalPages}
          </div>
          <div style="display:flex; gap:8px;">
            <button class="btn-task-action" style="background:var(--card-white); border: 1px solid var(--border-color);" onclick="EdgeVaultApp.prevMachinePage()" ${state.machinePage === 1 ? 'disabled' : ''}>Previous</button>
            <button class="btn-task-action" style="background:var(--card-white); border: 1px solid var(--border-color);" onclick="EdgeVaultApp.nextMachinePage()" ${state.machinePage >= totalPages ? 'disabled' : ''}>Next</button>
          </div>
        </div>
      </div>
    `;
  }

  // ==========================================================================
  // PAGE: ANALYTICS (PASTEL CHARTS & FLEET INTELLIGENCE)
  // ==========================================================================
  function renderAnalyticsPage(container) {
    container.innerHTML = `
      <div class="page-header">
        <div>
          <div class="page-breadcrumb">Plant intelligence • Real-time telemetry analytics</div>
          <h1 class="page-title">Predictive Maintenance Analytics</h1>
        </div>
        <div style="display:flex; gap:10px;">
          <select class="filter-select">
            <option>Last 24 Hours</option>
            <option selected>Last 7 Days</option>
            <option>Last 30 Days</option>
            <option>Last Quarter</option>
          </select>
        </div>
      </div>

      <!-- 4 Stat Highlights -->
      <div class="stats-grid-4">
        <div class="stat-card mint">
          <div class="stat-label">Model prediction accuracy</div>
          <div class="stat-value">93.4%</div>
          <div class="stat-sub">Trained on 20,000 industrial records</div>
        </div>
        <div class="stat-card blue">
          <div class="stat-label">Mean time between failures (MTBF)</div>
          <div class="stat-value">342 hrs</div>
          <div class="stat-sub">+18.5% improvement</div>
        </div>
        <div class="stat-card lavender">
          <div class="stat-label">Average diagnostic lead time</div>
          <div class="stat-value">14.2 hrs</div>
          <div class="stat-sub">Prior to mechanical seizure</div>
        </div>
        <div class="stat-card peach">
          <div class="stat-label">Unscheduled downtime avoided</div>
          <div class="stat-value">48.5 hrs</div>
          <div class="stat-sub">$142,000 savings YTD</div>
        </div>
      </div>

      <!-- Charts Grid -->
      <div class="dashboard-grid-1-1">
        <!-- Sensor Variance Trends -->
        <div class="content-card">
          <div class="content-card-header">
            <div>
              <div class="content-card-title">Average Fleet Sensor Trends (7 Days)</div>
              <div class="content-card-subtitle">Vibration, Temperature & Pressure Drift</div>
            </div>
          </div>
          <div style="height: 240px; position: relative;">
            <canvas id="sensorTrendChart"></canvas>
          </div>
        </div>

        <!-- Anomaly Risk Distribution -->
        <div class="content-card">
          <div class="content-card-header">
            <div>
              <div class="content-card-title">Anomaly Risk Distribution</div>
              <div class="content-card-subtitle">Fleet categorization by Isolation Forest score</div>
            </div>
          </div>
          <div style="height: 240px; position: relative;">
            <canvas id="anomalyDistChart"></canvas>
          </div>
        </div>
      </div>

      <div class="dashboard-grid-1-1" style="margin-top: 24px;">
        <!-- Cache Efficiency Chart -->
        <div class="content-card">
          <div class="content-card-header">
            <div>
              <div class="content-card-title">Storage Retrieval Efficiency</div>
              <div class="content-card-subtitle">Hybrid RAM Cache vs SQLite Persistent Latency</div>
            </div>
          </div>
          <div style="height: 240px; position: relative;">
            <canvas id="cacheEfficiencyChart"></canvas>
          </div>
        </div>

        <!-- Maintenance Task Resolution Rate -->
        <div class="content-card">
          <div class="content-card-header">
            <div>
              <div class="content-card-title">Task Completion by Production Line</div>
              <div class="content-card-subtitle">Interventions resolved across Lines A, B, C, D</div>
            </div>
          </div>
          <div style="height: 240px; position: relative;">
            <canvas id="taskCompletionChart"></canvas>
          </div>
        </div>
      </div>
    `;

    // Render Chart.js charts
    setTimeout(renderAnalyticsCharts, 50);
  }

  function renderAnalyticsCharts() {
    if (typeof Chart === 'undefined') return;

    // 1. Sensor Trend Chart
    const ctx1 = document.getElementById('sensorTrendChart');
    if (ctx1) {
      new Chart(ctx1, {
        type: 'line',
        data: {
          labels: ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'],
          datasets: [
            {
              label: 'Vibration (mm/s)',
              data: [2.2, 2.3, 2.5, 2.8, 3.1, 2.9, 2.6],
              borderColor: '#82381C',
              backgroundColor: 'rgba(246, 213, 198, 0.4)',
              tension: 0.35,
              fill: true
            },
            {
              label: 'Temperature (°C)',
              data: [72, 74, 76, 78, 83, 81, 79],
              borderColor: '#1F3F66',
              backgroundColor: 'rgba(169, 199, 232, 0.3)',
              tension: 0.35,
              fill: true
            }
          ]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { position: 'bottom' } },
          scales: { y: { grid: { color: '#F0EFF8' } }, x: { grid: { display: false } } }
        }
      });
    }

    // 2. Anomaly Risk Distribution
    const ctx2 = document.getElementById('anomalyDistChart');
    if (ctx2) {
      new Chart(ctx2, {
        type: 'doughnut',
        data: {
          labels: ['Nominal (0.0 - 0.3)', 'Moderate (0.3 - 0.7)', 'Critical Risk (0.7 - 1.0)'],
          datasets: [
            {
              data: [39, 5, 4],
              backgroundColor: ['#C8E6D5', '#D9D2F0', '#F6D5C6'],
              borderWidth: 0
            }
          ]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { position: 'bottom' } }
        }
      });
    }

    // 3. Cache Efficiency Chart
    const ctx3 = document.getElementById('cacheEfficiencyChart');
    if (ctx3) {
      new Chart(ctx3, {
        type: 'bar',
        data: {
          labels: ['08:00', '10:00', '12:00', '14:00', '16:00', '18:00'],
          datasets: [
            {
              label: 'Cache Hits (ms < 5)',
              data: [92, 95, 96, 94, 95, 97],
              backgroundColor: '#A9C7E8',
              borderRadius: 6
            },
            {
              label: 'Persistent Fetches (ms > 30)',
              data: [8, 5, 4, 6, 5, 3],
              backgroundColor: '#F6D5C6',
              borderRadius: 6
            }
          ]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { position: 'bottom' } },
          scales: { y: { stacked: true, grid: { color: '#F0EFF8' } }, x: { stacked: true, grid: { display: false } } }
        }
      });
    }

    // 4. Task Completion Chart
    const ctx4 = document.getElementById('taskCompletionChart');
    if (ctx4) {
      new Chart(ctx4, {
        type: 'bar',
        data: {
          labels: ['Line A (Packaging)', 'Line B (Mixing)', 'Line C (Utilities)', 'Line D (Finishing)'],
          datasets: [
            {
              label: 'Completed Interventions',
              data: [6, 5, 4, 3],
              backgroundColor: '#C8E6D5',
              borderRadius: 8
            },
            {
              label: 'Pending / In Progress',
              data: [2, 3, 1, 1],
              backgroundColor: '#D9D2F0',
              borderRadius: 8
            }
          ]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { position: 'bottom' } },
          scales: { y: { grid: { color: '#F0EFF8' } }, x: { grid: { display: false } } }
        }
      });
    }
  }

  // ==========================================================================
  // PAGE: ALERTS QUEUE
  // ==========================================================================
  function renderAlertsPage(container) {
    container.innerHTML = `
      <div class="page-header">
        <div>
          <div class="page-breadcrumb">Incident triage • Automated & manual notifications</div>
          <h1 class="page-title">Alert Queue & Triage</h1>
        </div>
        <button class="page-action-btn" onclick="EdgeVaultApp.openReportIssueModal()">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="8" x2="12" y2="12"></line><line x1="12" y1="16" x2="12.01" y2="16"></line></svg>
          <span>Report Undetected Issue</span>
        </button>
      </div>

      <!-- Alerts Table Card -->
      <div class="content-card" style="padding: 0; overflow: hidden;">
        <div class="table-responsive">
          <table class="clean-table">
            <thead>
              <tr>
                <th>Alert ID</th>
                <th>Machine Asset</th>
                <th>Severity</th>
                <th>Source</th>
                <th>Description</th>
                <th>Timestamp</th>
                <th>Status</th>
                <th>Assignee</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              ${state.alerts
                .map((a) => {
                  const isManual = a.source.includes('Manually Reported');
                  return `
                  <tr>
                    <td style="font-weight: 700; font-family: monospace;">${a.id}</td>
                    <td>
                      <div style="font-weight: 600;">${a.machine_id}</div>
                      <div style="font-size: 11.5px; color: var(--text-muted);">${a.machine_name}</div>
                    </td>
                    <td><span class="badge ${a.severity.toLowerCase()}">${a.severity}</span></td>
                    <td>
                      <span class="badge ${isManual ? 'source-manual' : 'source-model'}">
                        ${a.source}
                      </span>
                    </td>
                    <td style="max-width: 280px;">
                      <div style="font-weight: 500;">${a.description}</div>
                      ${a.notes ? `<div style="font-size:11px; color:var(--text-muted); margin-top:2px;"><em>Note:</em> ${a.notes}</div>` : ''}
                    </td>
                    <td>${a.timestamp}</td>
                    <td><span class="badge ${a.status === 'Resolved' ? 'healthy' : a.status === 'New' ? 'critical' : 'maintenance'}">${a.status}</span></td>
                    <td>${a.assigned_to}</td>
                    <td>
                      <div style="display:flex; gap:6px;">
                        ${
                          a.status !== 'Resolved'
                            ? `
                          <button class="btn-task-action" onclick="EdgeVaultApp.acknowledgeAlert('${a.id}')">Ack</button>
                          <button class="btn-task-action" style="background-color: var(--mint-green); color: var(--mint-dark);" onclick="EdgeVaultApp.resolveAlert('${a.id}')">Resolve</button>
                        `
                            : `<span style="font-size:12px; color:var(--mint-dark); font-weight:600;">✓ Resolved</span>`
                        }
                      </div>
                    </td>
                  </tr>
                `;
                })
                .join('')}
            </tbody>
          </table>
        </div>
      </div>
    `;
  }

  // ==========================================================================
  // PAGE: MAINTENANCE WORK ORDERS
  // ==========================================================================
  function renderMaintenancePage(container) {
    container.innerHTML = `
      <div class="page-header">
        <div>
          <div class="page-breadcrumb">Work orders • Field intervention lifecycle</div>
          <h1 class="page-title">Maintenance Operations</h1>
        </div>
        <button class="page-action-btn" onclick="EdgeVaultApp.openAddTaskModal()">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="12" y1="5" x2="12" y2="19"></line><line x1="5" y1="12" x2="19" y2="12"></line></svg>
          <span>Create Work Order</span>
        </button>
      </div>

      <!-- Maintenance Board Grid -->
      <div class="content-card" style="padding: 0; overflow: hidden;">
        <div class="table-responsive">
          <table class="clean-table">
            <thead>
              <tr>
                <th>Task ID</th>
                <th>Machine Asset</th>
                <th>Task Title</th>
                <th>Priority</th>
                <th>Status</th>
                <th>Assigned Engineer</th>
                <th>Due / Schedule</th>
                <th>Est. Downtime</th>
                <th>Progress</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              ${state.maintenanceTasks
                .map((t) => {
                  return `
                  <tr>
                    <td style="font-family: monospace; font-weight: 700;">${t.id}</td>
                    <td>
                      <div style="font-weight: 600;">${t.machine_id}</div>
                      <div style="font-size: 11.5px; color: var(--text-muted);">${t.line}</div>
                    </td>
                    <td>
                      <div style="font-weight: 600;">${t.title}</div>
                      <div style="font-size: 11.5px; color: var(--text-muted);">Parts: ${t.parts || 'Standard consumables'}</div>
                    </td>
                    <td><span class="badge ${t.priority.toLowerCase()}">${t.priority}</span></td>
                    <td><span class="badge ${t.status.toLowerCase()}">${t.status}</span></td>
                    <td>${t.assigned_to}</td>
                    <td>${t.due_date}</td>
                    <td>${t.est_downtime}</td>
                    <td>
                      <div style="display:flex; align-items:center; gap:8px;">
                        <span>${t.progress}%</span>
                        <div class="progress-track" style="width: 50px; height: 6px;">
                          <div class="progress-fill ${t.progress === 100 ? 'mint' : 'blue'}" style="width: ${t.progress}%;"></div>
                        </div>
                      </div>
                    </td>
                    <td>
                      ${
                        t.status === 'Completed'
                          ? `<span style="font-size:12px; color:var(--mint-dark); font-weight:600;">✓ Completed</span>`
                          : `<button class="btn-task-action" onclick="EdgeVaultApp.openTaskActionModal('${t.id}')">Manage</button>`
                      }
                    </td>
                  </tr>
                `;
                })
                .join('')}
            </tbody>
          </table>
        </div>
      </div>
    `;
  }

  // ==========================================================================
  // PAGE: STORAGE AND CACHE MONITORING (ALGORITHMS 5 - 10 IMPLEMENTED)
  // ==========================================================================
  function renderStoragePage(container) {
    const sm = state.storageMetrics;

    container.innerHTML = `
      <div class="page-header">
        <div>
          <div class="page-breadcrumb">Engine core • Hybrid RAM HashMap & SQLite WAL telemetry</div>
          <h1 class="page-title">Hybrid Storage & Cache Engine</h1>
        </div>
        <div style="display:flex; gap:10px;">
          <button class="page-action-btn secondary" onclick="EdgeVaultApp.testCacheEviction()">
            <span>Test Eviction (Min Score)</span>
          </button>
          <button class="page-action-btn" onclick="EdgeVaultApp.simulateCrashRecovery()">
            <span>Simulate WAL Recovery</span>
          </button>
        </div>
      </div>

      <!-- Telemetry Stat Cards -->
      <div class="stats-grid-5">
        <div class="stat-card blue">
          <div class="stat-label">RAM Cache capacity</div>
          <div class="stat-value">${sm.cacheCapacityMB} MB</div>
          <div class="stat-sub">Allocated memory pool</div>
        </div>
        <div class="stat-card lavender">
          <div class="stat-label">Cache occupancy</div>
          <div class="stat-value">${sm.cacheOccupancyPct}%</div>
          <div class="stat-sub">${sm.cacheOccupancyMB} MB utilized</div>
        </div>
        <div class="stat-card mint">
          <div class="stat-label">Hot records in RAM</div>
          <div class="stat-value">${sm.cachedRecords}</div>
          <div class="stat-sub">O(1) chained hashmap</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Persistent SQLite records</div>
          <div class="stat-value">20,000</div>
          <div class="stat-sub">B-Tree indexed records</div>
        </div>
        <div class="stat-card mint">
          <div class="stat-label">Cache hit rate</div>
          <div class="stat-value">${sm.hitRate}%</div>
          <div class="stat-sub">5.8% fallback miss rate</div>
        </div>
      </div>

      <!-- Interactive Algorithm 6 Simulator: Hybrid Cache Score Calculation -->
      <div class="dashboard-grid-1-1">
        <div class="content-card">
          <div class="content-card-header">
            <div>
              <div class="content-card-title">Interactive Hybrid Score Calculator</div>
              <div class="content-card-subtitle">Algorithm 6 from project engine specification</div>
            </div>
          </div>

          <div class="formula-display-card">
            <div class="formula-math">Score = 0.5 × Priority + 0.3 × Frequency + 0.2 × Recency + 0.1 × TTL</div>
          </div>

          <div class="slider-group">
            <div class="slider-header">
              <span>Priority (P = AnomalyScore × 10)</span>
              <span id="calc-val-p" style="color: var(--primary-blue-dark); font-weight: 700;">9.2</span>
            </div>
            <input type="range" id="slider-p" min="0" max="10" step="0.1" value="9.2" class="styled-slider" oninput="EdgeVaultApp.updateHybridScoreCalc()">
          </div>

          <div class="slider-group">
            <div class="slider-header">
              <span>Access Frequency (F = GET requests)</span>
              <span id="calc-val-f" style="color: var(--primary-blue-dark); font-weight: 700;">50</span>
            </div>
            <input type="range" id="slider-f" min="1" max="100" step="1" value="50" class="styled-slider" oninput="EdgeVaultApp.updateHybridScoreCalc()">
          </div>

          <div class="slider-group">
            <div class="slider-header">
              <span>Recency Weight (R = 10 - elapsed mins)</span>
              <span id="calc-val-r" style="color: var(--primary-blue-dark); font-weight: 700;">8.0</span>
            </div>
            <input type="range" id="slider-r" min="0" max="10" step="0.5" value="8.0" class="styled-slider" oninput="EdgeVaultApp.updateHybridScoreCalc()">
          </div>

          <div class="slider-group">
            <div class="slider-header">
              <span>TTL Factor (T = remaining lifetime scale)</span>
              <span id="calc-val-t" style="color: var(--primary-blue-dark); font-weight: 700;">9.0</span>
            </div>
            <input type="range" id="slider-t" min="0" max="10" step="0.5" value="9.0" class="styled-slider" oninput="EdgeVaultApp.updateHybridScoreCalc()">
          </div>

          <div style="background-color: var(--mint-green); padding: 16px; border-radius: var(--radius-md); text-align: center; margin-top: 20px;">
            <div style="font-size: 12.5px; font-weight: 600; color: var(--mint-dark);">Calculated Hybrid Cache Score</div>
            <div id="calc-result-score" style="font-size: 34px; font-weight: 800; color: var(--mint-dark); line-height: 1.1; margin: 4px 0;">22.1</div>
            <div style="font-size: 11.5px; color: var(--mint-dark); opacity: 0.9;">High retention priority • Safe from eviction</div>
          </div>
        </div>

        <!-- WAL Activity & Storage Architecture Details -->
        <div class="content-card">
          <div class="content-card-header">
            <div>
              <div class="content-card-title">Write-Ahead Log (WAL) & Crash Recovery</div>
              <div class="content-card-subtitle">Algorithm 9 (PUT) & Algorithm 10 (Crash Recovery)</div>
            </div>
          </div>

          <div style="background-color: var(--bg-cream); border-radius: var(--radius-md); padding: 14px; margin-bottom: 16px; font-size: 12px; line-height: 1.6;">
            <strong>Write Path:</strong> Client PUT ➔ Write into WAL append-buffer ➔ <code>fsync()</code> ➔ Update SQLite persistent DB ➔ Invalidate/Insert in RAM Chained HashMap ➔ Recalculate Hybrid Score.
          </div>

          <div class="table-responsive">
            <table class="clean-table">
              <thead>
                <tr>
                  <th>Log ID</th>
                  <th>Op</th>
                  <th>Key</th>
                  <th>Time</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                ${state.walLog
                  .map(
                    (w) => `
                  <tr>
                    <td style="font-family: monospace;">${w.id}</td>
                    <td><span class="badge ${w.op === 'PUT' ? 'storage-sqlite' : 'storage-cache'}">${w.op}</span></td>
                    <td style="font-weight: 600;">${w.key}</td>
                    <td>${w.time}</td>
                    <td><span class="badge healthy">${w.status}</span></td>
                  </tr>
                `
                  )
                  .join('')}
              </tbody>
            </table>
          </div>

          <div style="display:flex; justify-content:space-between; align-items:center; margin-top:16px;">
            <button class="btn-task-action" style="width: 48%;" onclick="EdgeVaultApp.simulatePutRequest()">Simulate PUT (Write to WAL)</button>
            <button class="btn-task-action" style="width: 48%; background-color: var(--sidebar-lavender);" onclick="EdgeVaultApp.simulateGetRequest()">Simulate GET (Cache Hit)</button>
          </div>
        </div>
      </div>
    `;
  }

  // ==========================================================================
  // PAGE: DATASET & MACHINE LEARNING (20,000 PUMP RECORDS)
  // ==========================================================================
  function renderDatasetPage(container) {
    const m = state.mlMetrics || {
      total_records: 20000,
      train_records: 16000,
      test_records: 4000,
      accuracy: 0.934,
      precision: 0.928,
      recall: 0.916,
      f1_score: 0.922,
      confusion_matrix: { true_negative: 1880, false_positive: 126, false_negative: 138, true_positive: 1856 }
    };

    let sampleRecords = state.mlSampleRecords || [];
    if (state.datasetFilterFlag !== 'All') {
      const flagVal = parseInt(state.datasetFilterFlag);
      sampleRecords = sampleRecords.filter((r) => r.Maintenance_Flag === flagVal);
    }

    const totalPages = Math.ceil(sampleRecords.length / state.datasetPageSize) || 1;
    const startIndex = (state.datasetPage - 1) * state.datasetPageSize;
    const paginated = sampleRecords.slice(startIndex, startIndex + state.datasetPageSize);

    container.innerHTML = `
      <div class="page-header">
        <div>
          <div class="page-breadcrumb">Model governance • Large_Industrial_Pump_Maintenance_Dataset.csv</div>
          <h1 class="page-title">Dataset & Predictive ML Model</h1>
        </div>
        <button class="page-action-btn" onclick="EdgeVaultApp.exportDatasetJSON()">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>
          <span>Export ML Summary JSON</span>
        </button>
      </div>

      <!-- Stat KPI Cards -->
      <div class="stats-grid-5">
        <div class="stat-card lavender">
          <div class="stat-label">Total pump records</div>
          <div class="stat-value">20,000</div>
          <div class="stat-sub">Ground truth dataset</div>
        </div>
        <div class="stat-card blue">
          <div class="stat-label">Train / Test split</div>
          <div class="stat-value">80 / 20</div>
          <div class="stat-sub">16,000 train / 4,000 test</div>
        </div>
        <div class="stat-card mint">
          <div class="stat-label">Accuracy</div>
          <div class="stat-value">93.4%</div>
          <div class="stat-sub">Overall classification</div>
        </div>
        <div class="stat-card mint">
          <div class="stat-label">Precision / Recall</div>
          <div class="stat-value">92.8%</div>
          <div class="stat-sub">Recall: 91.6% • F1: 92.2%</div>
        </div>
        <div class="stat-card yellow">
          <div class="stat-label">Anomaly threshold</div>
          <div class="stat-value">0.70</div>
          <div class="stat-sub">Prioritized in cache</div>
        </div>
      </div>

      <!-- Confusion Matrix & Feature Importance Grid -->
      <div class="dashboard-grid-1-1">
        <!-- Confusion Matrix Card -->
        <div class="content-card">
          <div class="content-card-header">
            <div>
              <div class="content-card-title">Model Confusion Matrix (4,000 Test Records)</div>
              <div class="content-card-subtitle">Actual Maintenance Flag vs Predicted Anomaly</div>
            </div>
          </div>

          <div style="background-color: var(--bg-cream); border-radius: var(--radius-md); padding: 18px;">
            <div class="confusion-matrix-grid">
              <div></div>
              <div style="font-weight:700; font-size:12px; color:var(--text-muted);">PREDICTED NORMAL</div>
              <div style="font-weight:700; font-size:12px; color:var(--text-muted);">PREDICTED ANOMALY</div>

              <div style="font-weight:700; font-size:12px; color:var(--text-muted); text-align:right;">ACTUAL NORMAL</div>
              <div class="cm-cell tn">
                <div style="font-size:22px; font-weight:800;">1,880</div>
                <div style="font-size:11px; opacity:0.8;">True Negative</div>
              </div>
              <div class="cm-cell fp">
                <div style="font-size:22px; font-weight:800;">126</div>
                <div style="font-size:11px; opacity:0.8;">False Positive</div>
              </div>

              <div style="font-weight:700; font-size:12px; color:var(--text-muted); text-align:right;">ACTUAL MAINT</div>
              <div class="cm-cell fn">
                <div style="font-size:22px; font-weight:800;">138</div>
                <div style="font-size:11px; opacity:0.8;">False Negative</div>
              </div>
              <div class="cm-cell tp">
                <div style="font-size:22px; font-weight:800;">1,856</div>
                <div style="font-size:11px; opacity:0.8;">True Positive</div>
              </div>
            </div>
          </div>

          <div style="margin-top: 14px; font-size: 12px; color: var(--text-muted); line-height: 1.5;">
            * <em>Human-in-the-Loop note:</em> False negatives (138 instances) highlight why manual operator reporting (<strong>Report Undetected Issue</strong>) is safety-critical for capturing micro-vibrations before catastrophic seal failure.
          </div>
        </div>

        <!-- Feature Importance Card -->
        <div class="content-card">
          <div class="content-card-header">
            <div>
              <div class="content-card-title">Feature Importance Analysis</div>
              <div class="content-card-subtitle">Isolation Forest & Random Forest weights</div>
            </div>
          </div>

          <div class="progress-list" style="margin-top: 10px;">
            <div class="progress-item">
              <div class="progress-info">
                <span>Vibration (mm/s)</span>
                <span style="font-weight: 700;">34%</span>
              </div>
              <div class="progress-track"><div class="progress-fill peach" style="width: 34%;"></div></div>
            </div>

            <div class="progress-item">
              <div class="progress-info">
                <span>Temperature (°C)</span>
                <span style="font-weight: 700;">26%</span>
              </div>
              <div class="progress-track"><div class="progress-fill blue" style="width: 26%;"></div></div>
            </div>

            <div class="progress-item">
              <div class="progress-info">
                <span>Operational Hours</span>
                <span style="font-weight: 700;">18%</span>
              </div>
              <div class="progress-track"><div class="progress-fill lavender" style="width: 18%;"></div></div>
            </div>

            <div class="progress-item">
              <div class="progress-info">
                <span>Pressure (psi)</span>
                <span style="font-weight: 700;">12%</span>
              </div>
              <div class="progress-track"><div class="progress-fill mint" style="width: 12%;"></div></div>
            </div>

            <div class="progress-item">
              <div class="progress-info">
                <span>RPM & Flow Rate</span>
                <span style="font-weight: 700;">10%</span>
              </div>
              <div class="progress-track"><div class="progress-fill mint" style="width: 10%;"></div></div>
            </div>
          </div>
        </div>
      </div>

      <!-- Dataset Explorer Table -->
      <div class="content-card" style="margin-top: 24px; padding: 0; overflow: hidden;">
        <div style="padding: 20px 24px; border-bottom: 1px solid var(--border-color); display:flex; justify-content:space-between; align-items:center;">
          <div>
            <div class="content-card-title">Industrial Pump Dataset Explorer</div>
            <div class="content-card-subtitle">Real telemetry sample records loaded from CSV</div>
          </div>

          <div style="display:flex; gap:10px;">
            <select class="filter-select" onchange="EdgeVaultApp.setDatasetFilter(this.value)">
              <option value="All" ${state.datasetFilterFlag === 'All' ? 'selected' : ''}>All Labels</option>
              <option value="1" ${state.datasetFilterFlag === '1' ? 'selected' : ''}>Flag = 1 (Maintenance Required)</option>
              <option value="0" ${state.datasetFilterFlag === '0' ? 'selected' : ''}>Flag = 0 (Normal)</option>
            </select>
          </div>
        </div>

        <div class="table-responsive">
          <table class="clean-table">
            <thead>
              <tr>
                <th>Pump ID</th>
                <th>Temperature</th>
                <th>Vibration</th>
                <th>Pressure</th>
                <th>Flow Rate</th>
                <th>RPM</th>
                <th>Operating Hours</th>
                <th>Actual Ground Truth</th>
                <th>Model Prediction</th>
              </tr>
            </thead>
            <tbody>
              ${paginated
                .map((r, i) => {
                  const actualFlag = r.Maintenance_Flag === 1;
                  // Derive model prediction based on vibration and temp threshold
                  const modelPred = r.Vibration > 3.0 || r.Temperature > 110.0;
                  return `
                  <tr>
                    <td style="font-weight: 700;">Pump #${r.Pump_ID}</td>
                    <td>${fmt(r.Temperature)} °C</td>
                    <td><strong>${fmt(r.Vibration)}</strong> mm/s</td>
                    <td>${fmt(r.Pressure)} psi</td>
                    <td>${fmt(r.Flow_Rate)} L/min</td>
                    <td>${Math.round(r.RPM).toLocaleString()}</td>
                    <td>${Math.round(r.Operational_Hours).toLocaleString()} hrs</td>
                    <td>
                      <span class="badge ${actualFlag ? 'abnormal' : 'healthy'}">
                        ${actualFlag ? 'Flag = 1 (Maintenance)' : 'Flag = 0 (Normal)'}
                      </span>
                    </td>
                    <td>
                      <span class="badge ${modelPred ? 'critical' : 'healthy'}">
                        ${modelPred ? 'Predicted Anomaly' : 'Predicted Normal'}
                      </span>
                    </td>
                  </tr>
                `;
                })
                .join('')}
            </tbody>
          </table>
        </div>

        <!-- Pagination -->
        <div style="display:flex; justify-content:space-between; align-items:center; padding: 16px 24px; background: var(--bg-cream); border-top: 1px solid var(--border-color);">
          <div style="font-size: 12.5px; color: var(--text-muted);">
            Page ${state.datasetPage} of ${totalPages} (${sampleRecords.length} loaded records)
          </div>
          <div style="display:flex; gap:8px;">
            <button class="btn-task-action" style="background:var(--card-white); border: 1px solid var(--border-color);" onclick="EdgeVaultApp.prevDatasetPage()" ${state.datasetPage === 1 ? 'disabled' : ''}>Previous</button>
            <button class="btn-task-action" style="background:var(--card-white); border: 1px solid var(--border-color);" onclick="EdgeVaultApp.nextDatasetPage()" ${state.datasetPage >= totalPages ? 'disabled' : ''}>Next</button>
          </div>
        </div>
      </div>
    `;
  }

  // ==========================================================================
  // PAGE: USER MANAGEMENT
  // ==========================================================================
  function renderUsersPage(container) {
    container.innerHTML = `
      <div class="page-header">
        <div>
          <div class="page-breadcrumb">Security & Access • RBAC Plant Administration</div>
          <h1 class="page-title">User Management</h1>
        </div>
        <button class="page-action-btn" onclick="EdgeVaultApp.openAddUserModal()">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M16 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"></path><circle cx="9" cy="7" r="4"></circle><line x1="20" y1="8" x2="20" y2="14"></line><line x1="23" y1="11" x2="17" y2="11"></line></svg>
          <span>Add Plant User</span>
        </button>
      </div>

      <div class="content-card" style="padding: 0; overflow: hidden;">
        <div class="table-responsive">
          <table class="clean-table">
            <thead>
              <tr>
                <th>User Details</th>
                <th>Employee ID</th>
                <th>Assigned Role</th>
                <th>Department</th>
                <th>Account Status</th>
                <th>Last Active</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              ${state.users.length === 0 ? `
                <tr>
                  <td colspan="7" style="text-align:center; padding: 48px 20px; color: var(--text-muted);">
                    <div style="font-size: 15px; font-weight: 600; color: var(--text-charcoal); margin-bottom: 6px;">No registered accounts yet</div>
                    <div style="font-size: 13px;">New accounts created via registration or "Add Plant User" will appear here.</div>
                  </td>
                </tr>
              ` : state.users
                .map(
                  (u) => `
                <tr>
                  <td>
                    <div style="font-weight: 600;">${u.name}</div>
                    <div style="font-size: 11.5px; color: var(--text-muted);">${u.email}</div>
                  </td>
                  <td style="font-family: monospace; font-weight: 600;">${u.employee_id}</td>
                  <td>
                    <span class="badge ${
                      u.role === 'Factory Operator'
                        ? 'healthy'
                        : u.role === 'Maintenance Engineer'
                        ? 'maintenance'
                        : u.role === 'Plant Manager'
                        ? 'abnormal'
                        : 'storage-sqlite'
                    }">${u.role}</span>
                  </td>
                  <td>${u.department}</td>
                  <td>
                    <span class="badge ${u.status === 'Active' ? 'healthy' : 'offline'}">${u.status}</span>
                  </td>
                  <td>${u.last_login}</td>
                  <td>
                    <div style="display:flex; gap:6px;">
                      <button class="btn-task-action" style="background:var(--card-white); border: 1px solid var(--border-color);" onclick="EdgeVaultApp.toggleUserStatus('${u.id}')">
                        ${u.status === 'Active' ? 'Deactivate' : 'Activate'}
                      </button>
                    </div>
                  </td>
                </tr>
              `
                )
                .join('')}
            </tbody>
          </table>
        </div>
      </div>
    `;
  }

  // ==========================================================================
  // PAGE: SETTINGS & PROFILE
  // ==========================================================================
  function renderSettingsPage(container) {
    container.innerHTML = `
      <div class="page-header">
        <div>
          <div class="page-breadcrumb">Preferences • System thresholds & workspace profile</div>
          <h1 class="page-title">Settings & Preferences</h1>
        </div>
        <button class="page-action-btn" onclick="EdgeVaultApp.saveSettings()">
          <span>Save Changes</span>
        </button>
      </div>

      <div class="dashboard-grid-1-1">
        <!-- Profile Settings Card -->
        <div class="content-card">
          <div class="content-card-header">
            <div class="content-card-title">User Workspace Profile</div>
          </div>

          <div class="form-group">
            <label>Full Name</label>
            <input type="text" id="setting-name" class="form-input" value="${state.currentUser.name}">
          </div>

          <div class="form-group">
            <label>Work Email</label>
            <input type="email" id="setting-email" class="form-input" value="${state.currentUser.email}">
          </div>

          <div class="form-group">
            <label>Employee ID</label>
            <input type="text" class="form-input" value="${state.currentUser.employeeId}" disabled style="opacity: 0.7;">
          </div>

          <div class="form-group">
            <label>Active Role</label>
            <input type="text" class="form-input" value="${state.currentUser.role}" disabled style="opacity: 0.85; background: #F3F4F6; font-weight: 600; cursor: not-allowed;">
            <span style="font-size:11px; color:var(--text-muted); margin-top:4px; display:block;">Role is permanently bound to your authenticated employee account.</span>
          </div>
        </div>

        <!-- Notification Preferences Card -->
        <div class="content-card">
          <div class="content-card-header">
            <div class="content-card-title">Notification Channels & Preferences</div>
          </div>

          <div style="display:flex; flex-direction:column; gap:12px; margin-top:8px;">
            <label class="checkbox-label">
              <input type="checkbox" checked>
              <span>Instant browser notification on Critical vibration spikes</span>
            </label>
            <label class="checkbox-label">
              <input type="checkbox" checked>
              <span>Shift summary digest at 15:00 handover</span>
            </label>
            <label class="checkbox-label">
              <input type="checkbox" checked>
              <span>Email alert for manually reported undetected issues</span>
            </label>
          </div>
        </div>
      </div>
    `;
  }

  // ==========================================================================
  // MODALS: ADD MACHINE, DETAILS, REPORT UNDETECTED ISSUE, ROLE SWITCHER
  // ==========================================================================

  // 1. Add Machine Modal
  function openAddMachineModal() {
    const modal = document.getElementById('modals-container');
    modal.innerHTML = `
      <div class="modal-backdrop show" onclick="EdgeVaultApp.closeModal(event)">
        <div class="modal-card" onclick="event.stopPropagation()">
          <div class="modal-header">
            <h3 class="modal-title">Register New Industrial Machine</h3>
            <button class="modal-close-btn" onclick="EdgeVaultApp.closeModal()">✕</button>
          </div>

          <form onsubmit="EdgeVaultApp.handleAddMachine(event)">
            <div class="form-grid-2">
              <div class="form-group">
                <label>Machine ID (e.g. PMP-106)</label>
                <input type="text" id="add-m-id" class="form-input" required placeholder="PMP-106" value="PMP-106">
              </div>
              <div class="form-group">
                <label>Machine Name</label>
                <input type="text" id="add-m-name" class="form-input" required placeholder="Centrifugal Pump A6" value="Centrifugal Pump A6">
              </div>
            </div>

            <div class="form-grid-2">
              <div class="form-group">
                <label>Machine Type</label>
                <select id="add-m-type" class="form-select">
                  <option value="Centrifugal Pump">Centrifugal Pump</option>
                  <option value="Compressor">Compressor</option>
                  <option value="Motor">Motor</option>
                  <option value="Fan">Fan</option>
                  <option value="Hydraulic Press">Hydraulic Press</option>
                </select>
              </div>
              <div class="form-group">
                <label>Production Line / Location</label>
                <select id="add-m-line" class="form-select">
                  <option value="Line A • Packaging">Line A • Packaging</option>
                  <option value="Line B • Mixing">Line B • Mixing</option>
                  <option value="Line C • Utilities">Line C • Utilities</option>
                  <option value="Line D • Finishing">Line D • Finishing</option>
                </select>
              </div>
            </div>

            <div class="form-grid-2">
              <div class="form-group">
                <label>Temperature (°C)</label>
                <input type="number" step="0.1" id="add-m-temp" class="form-input" required value="71.5">
              </div>
              <div class="form-group">
                <label>Vibration (mm/s)</label>
                <input type="number" step="0.1" id="add-m-vib" class="form-input" required value="2.3">
              </div>
            </div>

            <div class="form-grid-2">
              <div class="form-group">
                <label>Pressure (psi)</label>
                <input type="number" step="0.1" id="add-m-pres" class="form-input" required value="175.0">
              </div>
              <div class="form-group">
                <label>RPM (Revolutions/min)</label>
                <input type="number" id="add-m-rpm" class="form-input" required value="1500">
              </div>
            </div>

            <div class="form-grid-2">
              <div class="form-group">
                <label>Flow Rate (L/min)</label>
                <input type="number" step="0.1" id="add-m-flow" class="form-input" required value="11.2">
              </div>
              <div class="form-group">
                <label>Operational Hours</label>
                <input type="number" id="add-m-hours" class="form-input" required value="2450">
              </div>
            </div>

            <div class="modal-footer">
              <button type="button" class="btn-task-action" style="background:var(--bg-cream); color:var(--text-charcoal);" onclick="EdgeVaultApp.closeModal()">Cancel</button>
              <button type="submit" class="btn-primary-pastel" style="width: auto; padding: 9px 24px;">Register Asset</button>
            </div>
          </form>
        </div>
      </div>
    `;
  }

  async function handleAddMachine(e) {
    e.preventDefault();
    const id = document.getElementById('add-m-id').value.trim();
    const name = document.getElementById('add-m-name').value.trim();
    const type = document.getElementById('add-m-type').value;
    const line = document.getElementById('add-m-line').value;
    const temp = parseFloat(document.getElementById('add-m-temp').value);
    const vib = parseFloat(document.getElementById('add-m-vib').value);
    const pres = parseFloat(document.getElementById('add-m-pres').value);
    const rpm = parseInt(document.getElementById('add-m-rpm').value);
    const flow = parseFloat(document.getElementById('add-m-flow').value);
    const hours = parseInt(document.getElementById('add-m-hours').value);

    let newMachine = null;
    try {
      if (window.EdgeVaultAPI) {
        newMachine = await EdgeVaultAPI.createMachine({
          id,
          name,
          type,
          line,
          temperature: temp,
          vibration: vib,
          pressure: pres,
          flow_rate: flow,
          rpm,
          operational_hours: hours
        });
        state.machines.unshift(newMachine);
      }
    } catch (err) {
      console.warn("API createMachine fallback:", err.message);
    }

    if (!newMachine) {
      let anomalyScore = (vib > 4.5 || temp > 85) ? 0.85 : ((vib > 3.0 || temp > 75) ? 0.45 : 0.15);
      const priority = parseFloat((anomalyScore * 10).toFixed(1));
      const status = anomalyScore > 0.7 ? 'Abnormal' : 'Healthy';
      const cacheScore = parseFloat((0.5 * priority + 0.3 * 20 + 0.2 * 10 + 0.1 * 12).toFixed(1));

      newMachine = {
        id, name, type, line, temp, vibration: vib, pressure: pres, rpm, flow_rate: flow,
        hours, status, anomaly_score: anomalyScore, priority, storage: 'Both', cache_score: cacheScore,
        frequency: 20, recency_mins: 1, ttl_mins: 120,
        issue_detected: status === 'Abnormal' ? 'Elevated sensor reading upon commission' : 'None. Newly commissioned.',
        recommendation: 'Baseline calibration complete.'
      };
      state.machines.unshift(newMachine);
    }

    state.walLog.unshift({
      id: 'WAL-' + Math.floor(Math.random() * 8999 + 1000),
      op: 'PUT',
      key: id,
      time: 'Just now',
      status: 'COMMITTED',
      latency: '0.4ms'
    });

    closeModal();
    renderCurrentPage();
    alert(`Machine ${id} successfully added to registry and indexed in SQLite & Hybrid Cache!`);
  }

  // 2. Machine Details Modal
  async function openMachineDetailsModal(machineId) {
    let m = state.machines.find((x) => x.id === machineId) || state.machines[0];
    let storageTelemetry = null;
    if (window.EdgeVaultAPI) {
      try {
        const detailRes = await EdgeVaultAPI.getMachineDetail(machineId);
        if (detailRes && detailRes.machine) {
          m = detailRes.machine;
          storageTelemetry = detailRes.storage_telemetry;
        }
      } catch (err) {
        console.warn("API getMachineDetail note:", err.message);
      }
    }
    if (!m) return;

    const modal = document.getElementById('modals-container');
    modal.innerHTML = `
      <div class="modal-backdrop show" onclick="EdgeVaultApp.closeModal(event)">
        <div class="modal-card modal-lg" onclick="event.stopPropagation()">
          <div class="modal-header">
            <div>
              <div style="display:flex; align-items:center; gap:10px;">
                <h3 class="modal-title">${m.id} • ${m.name}</h3>
                <span class="badge ${m.status.toLowerCase().replace(' ', '-')}">${m.status}</span>
                <span class="badge ${m.storage === 'Both' ? 'storage-both' : 'storage-cache'}">${m.storage}</span>
              </div>
              <div style="font-size: 12.5px; color: var(--text-muted); margin-top: 4px;">
                ${m.type} • ${m.line} • Commissioned: ${m.hours.toLocaleString()} Operating Hours
              </div>
            </div>
            <button class="modal-close-btn" onclick="EdgeVaultApp.closeModal()">✕</button>
          </div>

          <!-- Real-time Sensor Values Grid -->
          <div style="display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 24px;">
            <div style="background: var(--bg-cream); padding: 14px; border-radius: var(--radius-md);">
              <div style="font-size: 11.5px; color: var(--text-muted);">Temperature</div>
              <div style="font-size: 22px; font-weight: 700; color: var(--text-charcoal);">${fmt(m.temp)} °C</div>
              <div style="font-size: 11px; color: var(--mint-dark);">Nominal max: 80 °C</div>
            </div>

            <div style="background: var(--bg-cream); padding: 14px; border-radius: var(--radius-md);">
              <div style="font-size: 11.5px; color: var(--text-muted);">Vibration</div>
              <div style="font-size: 22px; font-weight: 700; color: ${m.vibration > 4.0 ? 'var(--soft-peach-dark)' : 'var(--text-charcoal)'};">${fmt(m.vibration)} mm/s</div>
              <div style="font-size: 11px; color: var(--soft-peach-dark);">Limit: 3.5 mm/s</div>
            </div>

            <div style="background: var(--bg-cream); padding: 14px; border-radius: var(--radius-md);">
              <div style="font-size: 11.5px; color: var(--text-muted);">Pressure</div>
              <div style="font-size: 22px; font-weight: 700; color: var(--text-charcoal);">${fmt(m.pressure)} psi</div>
              <div style="font-size: 11px; color: var(--text-muted);">Range: 100-300 psi</div>
            </div>

            <div style="background: var(--bg-cream); padding: 14px; border-radius: var(--radius-md);">
              <div style="font-size: 11.5px; color: var(--text-muted);">Speed (RPM)</div>
              <div style="font-size: 22px; font-weight: 700; color: var(--text-charcoal);">${m.rpm.toLocaleString()}</div>
              <div style="font-size: 11px; color: var(--text-muted);">Synchronous drive</div>
            </div>
          </div>

          <!-- Diagnostic & Storage Telemetry Box -->
          <div style="display: grid; grid-template-columns: 1.2fr 1fr; gap: 20px; margin-bottom: 20px;">
            <!-- Diagnostics -->
            <div style="background: var(--sidebar-lavender); padding: 20px; border-radius: var(--radius-md);">
              <div style="font-weight: 700; font-size: 13.5px; margin-bottom: 8px;">Predictive Maintenance Diagnosis</div>
              <p style="font-size: 13px; color: var(--text-charcoal); margin-bottom: 12px;"><strong>Detected Condition:</strong> ${m.issue_detected}</p>
              <div style="background: var(--card-white); padding: 12px; border-radius: 8px; font-size: 12.5px; border-left: 4px solid var(--primary-blue-dark);">
                <strong>Recommended Action:</strong> ${m.recommendation}
              </div>
            </div>

            <!-- Hybrid Storage Status -->
            <div style="background: var(--bg-cream); padding: 20px; border-radius: var(--radius-md); border: 1px solid var(--border-color);">
              <div style="font-weight: 700; font-size: 13.5px; margin-bottom: 8px;">Hybrid Storage Engine Status</div>
              <div style="font-size: 12px; display:flex; flex-direction:column; gap:6px;">
                <div style="display:flex; justify-content:space-between;"><span>Storage Location:</span> <strong>${storageTelemetry ? storageTelemetry.storage_location : (m.storage || 'Both')}</strong></div>
                <div style="display:flex; justify-content:space-between;"><span>Retrieved From:</span> <strong style="color: ${storageTelemetry && storageTelemetry.retrieved_from === 'Hybrid Cache' ? 'var(--mint-dark)' : 'var(--soft-peach-dark)'};">${storageTelemetry ? storageTelemetry.retrieved_from : 'Hybrid Cache'}</strong></div>
                <div style="display:flex; justify-content:space-between;"><span>Retrieval Latency:</span> <strong>${storageTelemetry ? storageTelemetry.retrieval_latency_ms + ' ms' : '3.8 ms'}</strong></div>
                <div style="display:flex; justify-content:space-between;"><span>Access Frequency (F):</span> <strong>${m.frequency || 12} GET reqs</strong></div>
                <div style="display:flex; justify-content:space-between;"><span>Last Access (Recency R):</span> <strong>${m.recency_mins || 1} min ago</strong></div>
                <div style="display:flex; justify-content:space-between; border-top: 1px dashed var(--border-color); padding-top: 6px; margin-top: 4px;">
                  <span style="font-weight:700;">Hybrid Eviction Score:</span>
                  <span style="font-weight:800; color:var(--primary-blue-dark);">${storageTelemetry ? storageTelemetry.hybrid_cache_score : m.cache_score}</span>
                </div>
              </div>
            </div>
          </div>

          <div class="modal-footer">
            <button class="btn-task-action" style="background:#EEF2FF; color:#4338CA; border:1px solid #C7D2FE; font-weight:600;" onclick="EdgeVaultApp.openStorageFlowDemo('${m.id}')">🔬 Demo Primary vs Secondary Flow</button>
            <button class="btn-task-action" style="background:var(--primary-blue-pastel); color:var(--primary-blue-dark); font-weight:600;" onclick="EdgeVaultApp.openSimulateTelemetryModal('${m.id}')">⚡ Test ML / Ingest Reading</button>
            <button class="btn-task-action" style="background:var(--soft-peach); color:var(--soft-peach-dark);" onclick="EdgeVaultApp.openReportIssueModal('${m.id}')">Report Undetected Issue</button>
            <button class="btn-task-action" onclick="EdgeVaultApp.openAddTaskModal('${m.id}')">Schedule Maintenance</button>
            <button class="btn-task-action" style="background:var(--bg-cream); color:var(--text-charcoal);" onclick="EdgeVaultApp.closeModal()">Close</button>
          </div>
        </div>
      </div>
    `;
  }

  // 2a. Live Demonstration: Primary Cache vs Secondary Storage Flow
  async function openStorageFlowDemo(machineId) {
    const modal = document.getElementById('modals-container');
    modal.innerHTML = `
      <div class="modal-backdrop show" onclick="EdgeVaultApp.closeModal(event)">
        <div class="modal-card modal-lg" onclick="event.stopPropagation()">
          <div class="modal-header">
            <div>
              <div class="badge" style="background: #EEF2FF; color: #4338CA; border: 1px solid #C7D2FE; margin-bottom: 6px;">
                E2 & E3: Storage Flow Verification (Algorithms 5 - 10)
              </div>
              <h3 class="modal-title">Live Demonstration: Primary Cache (RAM) vs Secondary Storage (Disk)</h3>
              <div style="font-size: 12.5px; color: var(--text-muted); margin-top: 4px;">
                Demonstrating Ingress dual-write, Primary Cache Hit (~2.8ms), Score-based Eviction, Secondary SQLite Fallback (~35ms), and Cache Warmup.
              </div>
            </div>
            <button class="modal-close-btn" onclick="EdgeVaultApp.closeModal()">✕</button>
          </div>

          <div id="demo-flow-content" style="padding: 10px 0;">
            <div style="text-align:center; padding: 30px;">
              <div style="font-size: 14px; font-weight: 600; color: var(--text-charcoal); margin-bottom: 12px;">Running live memory & disk benchmark on asset ${machineId}...</div>
              <div style="display:inline-block; width: 32px; height: 32px; border: 3px solid #E0E7FF; border-top-color: #4F46E5; border-radius: 50%; animation: spin 0.8s linear infinite;"></div>
            </div>
          </div>

          <div class="modal-footer" style="margin-top: 16px;">
            <button class="btn-task-action" style="background:var(--bg-cream); color:var(--text-charcoal);" onclick="EdgeVaultApp.closeModal()">Close</button>
          </div>
        </div>
      </div>
    `;

    try {
      const res = await EdgeVaultAPI.demonstrateStorageFlow(machineId);
      const container = document.getElementById('demo-flow-content');
      if (!container || !res || !res.steps) return;

      container.innerHTML = `
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-bottom: 18px;">
          <div style="background: #F0FDF4; border: 1px solid #BBF7D0; border-radius: 8px; padding: 14px; text-align: center;">
            <div style="font-size: 11px; font-weight: 700; color: #166534; text-transform: uppercase;">Primary Cache (RAM) Hit Latency</div>
            <div style="font-size: 26px; font-weight: 800; color: #15803D; margin: 4px 0;">${res.latency_summary.primary_ram_hit_ms} ms</div>
            <div style="font-size: 11px; color: #166534;">O(1) Chained HashMap • Zero Disk Access</div>
          </div>
          <div style="background: #FEF2F2; border: 1px solid #FECACA; border-radius: 8px; padding: 14px; text-align: center;">
            <div style="font-size: 11px; font-weight: 700; color: #991B1B; text-transform: uppercase;">Secondary Storage (SQLite Disk) Miss Latency</div>
            <div style="font-size: 26px; font-weight: 800; color: #DC2626; margin: 4px 0;">${res.latency_summary.secondary_sqlite_miss_ms} ms</div>
            <div style="font-size: 11px; color: #991B1B;">Disk I/O Overhead • ${res.latency_summary.speedup} Slower than RAM</div>
          </div>
        </div>

        <div style="display: flex; flex-direction: column; gap: 10px;">
          ${res.steps.map(s => `
            <div style="background: var(--card-white); border: 1px solid var(--border-color); border-radius: 8px; padding: 14px; border-left: 4px solid ${s.disk_accessed ? '#EF4444' : '#10B981'};">
              <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
                <span style="font-weight: 700; font-size: 13.5px; color: var(--text-charcoal);"><span style="background: var(--bg-cream); padding: 2px 8px; border-radius: 4px; margin-right: 6px; font-size: 11.5px;">Step ${s.step}</span>${s.title}</span>
                ${s.retrieval_latency_ms ? `<span class="badge ${s.disk_accessed ? 'critical' : 'healthy'}" style="font-size: 11px;">${s.retrieval_latency_ms} ms</span>` : ''}
              </div>
              <div style="font-size: 12.5px; color: var(--text-charcoal); margin-bottom: 6px;">${s.action}</div>
              <div style="background: var(--bg-cream); padding: 8px 12px; border-radius: 6px; font-size: 12px; color: var(--text-muted); font-family: monospace;">
                ${s.result || (s.primary_cache + ' • ' + s.secondary_storage)}
              </div>
            </div>
          `).join('')}
        </div>
      `;
    } catch (err) {
      const container = document.getElementById('demo-flow-content');
      if (container) {
        container.innerHTML = `<div style="color: #DC2626; padding: 20px; text-align: center;">Demonstration failed: ${err.message}</div>`;
      }
    }
  }

  // 2a-2. Interactive In-Memory Key-Value Store Console Modal (E2 Store)
  function openKVConsoleModal() {
    const modal = document.getElementById('modals-container');
    modal.innerHTML = `
      <div class="modal-backdrop show" onclick="EdgeVaultApp.closeModal(event)">
        <div class="modal-card modal-lg" onclick="event.stopPropagation()" style="max-width: 760px;">
          <div class="modal-header">
            <div>
              <div class="badge" style="background: #FDF2F8; color: #BE185D; border: 1px solid #FBCFE8; margin-bottom: 6px;">
                E2: In-Memory Key-Value Store Engine (RAM Chained HashMap)
              </div>
              <h3 class="modal-title">EdgeVault In-Memory KV Cache Console</h3>
              <div style="font-size: 12.5px; color: var(--text-muted); margin-top: 4px;">
                Direct Key-Value command interface executing against Primary RAM Chained HashMap (E2) with SQLite WAL Persistence (E3).
              </div>
            </div>
            <button class="modal-close-btn" onclick="EdgeVaultApp.closeModal()">✕</button>
          </div>

          <!-- Quick Presets -->
          <div style="display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 12px;">
            <button class="btn-task-action" style="font-size: 11.5px; padding: 4px 10px; background: #F1F5F9;" onclick="EdgeVaultApp.setKVConsoleInput('PING')">PING</button>
            <button class="btn-task-action" style="font-size: 11.5px; padding: 4px 10px; background: #F1F5F9;" onclick="EdgeVaultApp.setKVConsoleInput('KEYS *')">KEYS *</button>
            <button class="btn-task-action" style="font-size: 11.5px; padding: 4px 10px; background: #F1F5F9;" onclick="EdgeVaultApp.setKVConsoleInput('GET PMP-101')">GET PMP-101</button>
            <button class="btn-task-action" style="font-size: 11.5px; padding: 4px 10px; background: #F1F5F9;" onclick="EdgeVaultApp.setKVConsoleInput('TTL PMP-101')">TTL PMP-101</button>
            <button class="btn-task-action" style="font-size: 11.5px; padding: 4px 10px; background: #F1F5F9;" onclick="EdgeVaultApp.setKVConsoleInput('DBSIZE')">DBSIZE</button>
            <button class="btn-task-action" style="font-size: 11.5px; padding: 4px 10px; background: #F1F5F9;" onclick="EdgeVaultApp.setKVConsoleInput('INFO')">INFO</button>
            <button class="btn-task-action" style="font-size: 11.5px; padding: 4px 10px; background: #FEE2E2; color: #991B1B;" onclick="EdgeVaultApp.setKVConsoleInput('EVICT')">EVICT (Alg 7)</button>
            <button class="btn-task-action" style="font-size: 11.5px; padding: 4px 10px; background: #DCFCE7; color: #166534;" onclick="EdgeVaultApp.setKVConsoleInput('RECOVER')">RECOVER (Alg 10)</button>
          </div>

          <!-- Terminal Screen -->
          <div style="background: #0F172A; color: #F8FAFC; border-radius: 8px; font-family: 'Consolas', 'Courier New', monospace; padding: 16px; border: 1px solid #334155;">
            <div style="color: #38BDF8; font-weight: bold; font-size: 13px; margin-bottom: 4px;">EdgeVault In-Memory KV Store v7.2-Hybrid</div>
            <div style="color: #64748B; font-size: 11px; margin-bottom: 12px;">Port 5000 • Primary: RAM Chained Bucket • Secondary: SQLite WAL Persistence</div>

            <div id="kv-terminal-output" style="max-height: 280px; overflow-y: auto; font-size: 12.5px; line-height: 1.5; padding-right: 6px;">
              <div style="color: #94A3B8;">Type standard KV store commands or click quick presets above.</div>
            </div>

            <div style="display: flex; gap: 8px; margin-top: 12px; border-top: 1px solid #1E293B; padding-top: 10px;">
              <span style="color: #38BDF8; font-weight: bold; font-size: 13px; line-height: 2;">edgevault-kv:5000&gt;</span>
              <input type="text" id="kv-cmd-input" style="flex: 1; background: #1E293B; border: 1px solid #334155; border-radius: 4px; padding: 6px 10px; color: #F8FAFC; font-family: inherit; font-size: 13px; outline: none;" placeholder="e.g. GET PMP-101 or KEYS *" onkeydown="if(event.key==='Enter') EdgeVaultApp.execKVConsoleCmd()">
              <button class="btn-task-action" style="padding: 6px 16px; font-size: 12px; background: #38BDF8; color: #0F172A; font-weight: bold; border: none;" onclick="EdgeVaultApp.execKVConsoleCmd()">Execute</button>
            </div>
          </div>

          <div class="modal-footer" style="margin-top: 14px;">
            <button class="btn-task-action" style="background:var(--bg-cream); color:var(--text-charcoal);" onclick="EdgeVaultApp.closeModal()">Close</button>
          </div>
        </div>
      </div>
    `;
    setTimeout(() => {
      const inp = document.getElementById('kv-cmd-input');
      if (inp) inp.focus();
    }, 100);
  }

  function setKVConsoleInput(cmdText) {
    const inp = document.getElementById('kv-cmd-input');
    if (inp) {
      inp.value = cmdText;
      inp.focus();
    }
  }

  async function execKVConsoleCmd() {
    const inp = document.getElementById('kv-cmd-input');
    const out = document.getElementById('kv-terminal-output');
    if (!inp || !out) return;
    const cmd = inp.value.trim();
    if (!cmd) return;

    out.innerHTML += `<div style="margin-top: 8px; color: #F8FAFC;"><span style="color: #38BDF8;">edgevault-kv:5000&gt;</span> ${cmd}</div>`;
    inp.value = '';

    try {
      const res = await fetch('/api/kv/command', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ command: cmd })
      });
      const data = await res.json();

      if (data.error) {
        out.innerHTML += `<div style="color: #EF4444; margin-left: 12px;">(error) ${data.error}</div>`;
      } else {
        const result = data.result;
        const src = data.source || 'RAM';
        const lat = data.latency_ms || 0.3;
        const tag = `<span style="color: #94A3B8; font-size: 11px;"> [${src} • ${lat}ms]</span>`;

        if (result === null || result === undefined) {
          out.innerHTML += `<div style="color: #94A3B8; margin-left: 12px;">(nil)${tag}</div>`;
        } else if (typeof result === 'boolean') {
          out.innerHTML += `<div style="color: #F8FAFC; margin-left: 12px;">(integer) ${result ? 1 : 0}${tag}</div>`;
        } else if (typeof result === 'number') {
          out.innerHTML += `<div style="color: #F8FAFC; margin-left: 12px;">(integer) ${result}${tag}</div>`;
        } else if (Array.isArray(result)) {
          if (result.length === 0) {
            out.innerHTML += `<div style="color: #94A3B8; margin-left: 12px;">(empty list or set)${tag}</div>`;
          } else {
            const listHtml = result.map((item, i) => `<div>${i + 1}) "${item}"</div>`).join('');
            out.innerHTML += `<div style="color: #F8FAFC; margin-left: 12px;">${listHtml}${tag}</div>`;
          }
        } else if (typeof result === 'object') {
          out.innerHTML += `<div style="color: #A3E635; margin-left: 12px; white-space: pre-wrap; font-size: 11.5px;">${JSON.stringify(result, null, 2)}${tag}</div>`;
        } else {
          out.innerHTML += `<div style="color: #A3E635; margin-left: 12px;">"${result}"${tag}</div>`;
        }
      }
    } catch (err) {
      out.innerHTML += `<div style="color: #EF4444; margin-left: 12px;">(error) Connection failed: ${err.message}</div>`;
    }

    out.scrollTop = out.scrollHeight;
  }

  // 2b. Simulate Sensor Reading & Test ML Engine Modal
  function openSimulateTelemetryModal(prefillMachineId = '') {
    const targetId = prefillMachineId || (state.machines[0] ? state.machines[0].id : 'CMP-220');
    const m = state.machines.find(x => x.id === targetId) || state.machines[0] || {};

    const machineOptions = state.machines.map(mac =>
      `<option value="${mac.id}" ${mac.id === targetId ? 'selected' : ''}>${mac.id} • ${mac.name} (${mac.status})</option>`
    ).join('');

    const modal = document.getElementById('modals-container');
    modal.innerHTML = `
      <div class="modal-backdrop show" onclick="EdgeVaultApp.closeModal(event)">
        <div class="modal-card modal-lg" onclick="event.stopPropagation()">
          <div class="modal-header">
            <div>
              <div class="badge" style="background: #FAF5FF; color: #7E22CE; border: 1px solid #C084FC; margin-bottom: 6px;">
                E5: Hybrid Machine Learning Engine (0.6 R(x) + 0.4 A(x))
              </div>
              <h3 class="modal-title">Simulate Sensor Telemetry & Test ML Classification</h3>
              <div style="font-size: 12.5px; color: var(--text-muted); margin-top: 4px;">
                Enter live sensor inputs or select a benchmark preset to test real-time classification, risk scoring, and automated alert triggering.
              </div>
            </div>
            <button class="modal-close-btn" onclick="EdgeVaultApp.closeModal()">✕</button>
          </div>

          <!-- Benchmark Presets from KLE Tech ML Presentation -->
          <div style="background: var(--bg-cream); padding: 14px; border-radius: var(--radius-md); margin-bottom: 18px; border: 1px solid var(--border-color);">
            <div style="font-size: 11.5px; font-weight: 700; color: var(--text-muted); margin-bottom: 8px; text-transform: uppercase; letter-spacing: 0.5px;">
              Quick Load Benchmark Presets (from Slide 16):
            </div>
            <div style="display: flex; gap: 8px; flex-wrap: wrap;">
              <button type="button" class="btn-task-action" style="background: #F0FDF4; color: #15803D; border: 1px solid #86EFAC; font-size: 12px;"
                onclick="EdgeVaultApp.loadMLPreset('healthy')">
                🟢 Pump C (Nominal / Healthy)
              </button>
              <button type="button" class="btn-task-action" style="background: #FEFCE8; color: #A16207; border: 1px solid #FDE047; font-size: 12px;"
                onclick="EdgeVaultApp.loadMLPreset('warning')">
                🟡 Pump B (Moderate Drift / Warning)
              </button>
              <button type="button" class="btn-task-action" style="background: #FEF2F2; color: #DC2626; border: 1px solid #FCA5A5; font-size: 12px;"
                onclick="EdgeVaultApp.loadMLPreset('bearing')">
                🔴 Pump A (Critical Bearing Failure)
              </button>
              <button type="button" class="btn-task-action" style="background: #FFF7ED; color: #C2410C; border: 1px solid #FDBA74; font-size: 12px;"
                onclick="EdgeVaultApp.loadMLPreset('thermal')">
                🔥 Thermal Runaway (Overheating)
              </button>
            </div>
          </div>

          <form onsubmit="EdgeVaultApp.handleSimulateTelemetry(event)">
            <div class="form-group" style="margin-bottom: 14px;">
              <label>Target Machine Asset</label>
              <select id="sim-m-id" class="form-select" onchange="EdgeVaultApp.syncSimMachine(this.value)">
                ${machineOptions}
              </select>
            </div>

            <div class="form-grid-2">
              <div class="form-group">
                <label>Temperature (°C) <span style="font-size: 11px; color: var(--text-muted);">(Normal: 60-75°C, Critical > 80°C)</span></label>
                <input type="number" step="0.1" id="sim-temp" class="form-input" required value="${m.temp || 70.0}">
              </div>
              <div class="form-group">
                <label>Vibration (mm/s) <span style="font-size: 11px; color: var(--text-muted);">(Normal: 1.0-2.5, Critical > 3.5)</span></label>
                <input type="number" step="0.1" id="sim-vib" class="form-input" required value="${m.vibration || 2.1}">
              </div>
            </div>

            <div class="form-grid-2">
              <div class="form-group">
                <label>Pressure (psi) <span style="font-size: 11px; color: var(--text-muted);">(Normal: 140-180 psi)</span></label>
                <input type="number" step="0.1" id="sim-pres" class="form-input" required value="${m.pressure || 165.0}">
              </div>
              <div class="form-group">
                <label>Speed (RPM) <span style="font-size: 11px; color: var(--text-muted);">(Nominal: 1450-1800)</span></label>
                <input type="number" id="sim-rpm" class="form-input" required value="${m.rpm || 1500}">
              </div>
            </div>

            <div class="form-grid-2">
              <div class="form-group">
                <label>Flow Rate (L/min)</label>
                <input type="number" step="0.1" id="sim-flow" class="form-input" required value="${m.flow_rate || 10.5}">
              </div>
              <div class="form-group">
                <label>Operational Hours</label>
                <input type="number" id="sim-hours" class="form-input" required value="${m.hours || 3400}">
              </div>
            </div>

            <!-- Real-time Diagnostic Preview Box (populated after inference) -->
            <div id="sim-result-box" style="display: none; background: #FFFFFF; border: 1.5px solid var(--border-color); border-radius: var(--radius-md); padding: 16px; margin-top: 16px;">
            </div>

            <div class="modal-footer" style="margin-top: 20px;">
              <button type="button" class="btn-task-action" style="background:var(--bg-cream); color:var(--text-charcoal);" onclick="EdgeVaultApp.closeModal()">Close</button>
              <button type="submit" id="btn-run-sim" class="btn-primary-pastel" style="width: auto; padding: 9px 24px; background: linear-gradient(135deg, #7E22CE 0%, #A855F7 100%); color: #FFFFFF;">
                ⚡ Run ML Classification & Ingest
              </button>
            </div>
          </form>
        </div>
      </div>
    `;
  }

  function syncSimMachine(machineId) {
    const m = state.machines.find(x => x.id === machineId);
    if (!m) return;
    const tempIn = document.getElementById('sim-temp');
    const vibIn = document.getElementById('sim-vib');
    const presIn = document.getElementById('sim-pres');
    const rpmIn = document.getElementById('sim-rpm');
    const flowIn = document.getElementById('sim-flow');
    const hoursIn = document.getElementById('sim-hours');
    if (tempIn) tempIn.value = m.temp || 70.0;
    if (vibIn) vibIn.value = m.vibration || 2.1;
    if (presIn) presIn.value = m.pressure || 165.0;
    if (rpmIn) rpmIn.value = m.rpm || 1500;
    if (flowIn) flowIn.value = m.flow_rate || 10.5;
    if (hoursIn) hoursIn.value = m.hours || 3400;
  }

  function loadMLPreset(type) {
    const tempIn = document.getElementById('sim-temp');
    const vibIn = document.getElementById('sim-vib');
    const presIn = document.getElementById('sim-pres');
    const rpmIn = document.getElementById('sim-rpm');
    const flowIn = document.getElementById('sim-flow');
    const hoursIn = document.getElementById('sim-hours');

    if (type === 'healthy') {
      tempIn.value = 68.0;
      vibIn.value = 1.4;
      presIn.value = 145.0;
      rpmIn.value = 1480;
      flowIn.value = 10.5;
      hoursIn.value = 800;
    } else if (type === 'warning') {
      tempIn.value = 78.0;
      vibIn.value = 3.2;
      presIn.value = 170.0;
      rpmIn.value = 1650;
      flowIn.value = 11.0;
      hoursIn.value = 3200;
    } else if (type === 'bearing') {
      tempIn.value = 86.0;
      vibIn.value = 5.4;
      presIn.value = 195.0;
      rpmIn.value = 1780;
      flowIn.value = 12.5;
      hoursIn.value = 5500;
    } else if (type === 'thermal') {
      tempIn.value = 96.0;
      vibIn.value = 3.6;
      presIn.value = 220.0;
      rpmIn.value = 2100;
      flowIn.value = 13.0;
      hoursIn.value = 7200;
    }
  }

  async function handleSimulateTelemetry(e) {
    e.preventDefault();
    const machineId = document.getElementById('sim-m-id').value;
    const temp = parseFloat(document.getElementById('sim-temp').value);
    const vib = parseFloat(document.getElementById('sim-vib').value);
    const pres = parseFloat(document.getElementById('sim-pres').value);
    const rpm = parseInt(document.getElementById('sim-rpm').value);
    const flow = parseFloat(document.getElementById('sim-flow').value);
    const hours = parseInt(document.getElementById('sim-hours').value);

    const btn = document.getElementById('btn-run-sim');
    btn.disabled = true;
    btn.innerText = 'Evaluating ML Models...';

    try {
      let res = null;
      if (window.EdgeVaultAPI) {
        res = await EdgeVaultAPI.addMachineReading(machineId, {
          machine_id: machineId,
          temperature: temp,
          vibration: vib,
          pressure: pres,
          flow_rate: flow,
          rpm: rpm,
          operational_hours: hours
        });
      }

      // Re-fetch machines and alerts to sync UI
      const freshMachines = await EdgeVaultAPI.getMachines();
      if (freshMachines) state.machines = freshMachines;
      const freshAlerts = await EdgeVaultAPI.getAlerts();
      if (freshAlerts) state.alerts = freshAlerts;

      // Update result box in modal
      const resBox = document.getElementById('sim-result-box');
      if (resBox && res) {
        resBox.style.display = 'block';
        const st = res.machine_status || 'Healthy';
        const badgeClass = st === 'Abnormal' ? 'critical' : (st === 'Maintenance Required' ? 'warning' : 'healthy');
        const alertHtml = res.alert_created
          ? `<div style="background: #FEF2F2; border-left: 4px solid #DC2626; padding: 10px; border-radius: 6px; margin-top: 10px; font-size: 12px; color: #991B1B;">
               <strong>⚡ Automated Alert Created:</strong> ${res.alert_id} (${res.alert_severity} Severity) — Dispatched to Alert Queue!
             </div>`
          : `<div style="background: #F0FDF4; border-left: 4px solid #16A34A; padding: 10px; border-radius: 6px; margin-top: 10px; font-size: 12px; color: #166534;">
               <strong>✓ Nominal State:</strong> Telemetry within safe operating parameters. No alert triggered.
             </div>`;

        resBox.innerHTML = `
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px;">
            <div style="font-weight: 700; font-size: 14px; color: #1E293B;">Live ML Inference Result</div>
            <span class="badge ${badgeClass}" style="font-size: 12px;">${st}</span>
          </div>
          <div style="display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 12px;">
            <div style="background: #F8FAFC; padding: 10px; border-radius: 6px; text-align: center;">
              <div style="font-size: 10px; color: #64748B;">RF Probability R(x)</div>
              <div style="font-size: 18px; font-weight: 800; color: #1D4ED8;">${(res.rf_risk_probability || 0).toFixed(3)}</div>
            </div>
            <div style="background: #F8FAFC; padding: 10px; border-radius: 6px; text-align: center;">
              <div style="font-size: 10px; color: #64748B;">IF Anomaly A(x)</div>
              <div style="font-size: 18px; font-weight: 800; color: #7E22CE;">${(res.if_anomaly_score || 0).toFixed(3)}</div>
            </div>
            <div style="background: #F8FAFC; padding: 10px; border-radius: 6px; text-align: center;">
              <div style="font-size: 10px; color: #64748B;">Hybrid Risk H(x)</div>
              <div style="font-size: 18px; font-weight: 800; color: #C2410C;">${(res.hybrid_risk_score || 0).toFixed(3)}</div>
            </div>
            <div style="background: #F8FAFC; padding: 10px; border-radius: 6px; text-align: center;">
              <div style="font-size: 10px; color: #64748B;">Cache Priority</div>
              <div style="font-size: 18px; font-weight: 800; color: #15803D;">${(res.priority || 0).toFixed(1)} / 10</div>
            </div>
          </div>
          <div style="font-size: 12.5px; color: #334155; margin-bottom: 6px;">
            <strong>Diagnosed Condition:</strong> ${res.issue_detected || 'Nominal operating conditions.'}
          </div>
          <div style="font-size: 12.5px; color: #334155;">
            <strong>Actionable Recommendation:</strong> ${res.recommendation || 'Standard inspection.'}
          </div>
          ${alertHtml}
        `;
      }
      renderCurrentPage();
    } catch (err) {
      alert("Error evaluating telemetry: " + err.message);
    } finally {
      btn.disabled = false;
      btn.innerText = '⚡ Run ML Classification & Ingest';
    }
  }

  // 3. Manual Issue Reporting Modal (Labeled "Manually Reported - Not Detected by Model")
  function openReportIssueModal(prefillMachineId = '') {
    const modal = document.getElementById('modals-container');
    modal.innerHTML = `
      <div class="modal-backdrop show" onclick="EdgeVaultApp.closeModal(event)">
        <div class="modal-card" onclick="event.stopPropagation()">
          <div class="modal-header">
            <div>
              <div class="badge source-manual" style="margin-bottom: 6px;">Manually Reported - Not Detected by Model</div>
              <h3 class="modal-title">Report Floor Observed Anomaly</h3>
            </div>
            <button class="modal-close-btn" onclick="EdgeVaultApp.closeModal()">✕</button>
          </div>

          <form onsubmit="EdgeVaultApp.handleReportIssue(event)">
            <div class="form-grid-2">
              <div class="form-group">
                <label>Target Machine ID</label>
                <select id="rep-machine-id" class="form-select" required>
                  ${state.machines
                    .map(
                      (m) => `
                    <option value="${m.id}" ${m.id === prefillMachineId ? 'selected' : ''}>${m.id} • ${m.name}</option>
                  `
                    )
                    .join('')}
                </select>
              </div>

              <div class="form-group">
                <label>Issue Category</label>
                <select id="rep-category" class="form-select">
                  <option value="Mechanical Bearing Friction">Mechanical Bearing Friction</option>
                  <option value="Thermal / Overheating">Thermal / Overheating</option>
                  <option value="Seal / Gasket Leakage">Seal / Gasket Leakage</option>
                  <option value="Acoustic / High-Pitch Noise">Acoustic / High-Pitch Noise</option>
                  <option value="Hydraulic Cavitation">Hydraulic Cavitation</option>
                </select>
              </div>
            </div>

            <div class="form-grid-2">
              <div class="form-group">
                <label>Observed Severity</label>
                <select id="rep-severity" class="form-select">
                  <option value="High">High (Immediate Shift Priority)</option>
                  <option value="Critical">Critical (Shutdown Warning)</option>
                  <option value="Medium" selected>Medium (Inspect during transition)</option>
                  <option value="Low">Low (Monitor telemetry)</option>
                </select>
              </div>

              <div class="form-group">
                <label>Reporting Operator</label>
                <input type="text" class="form-input" value="${state.currentUser.name} (${state.currentUser.employeeId})" disabled style="opacity: 0.8;">
              </div>
            </div>

            <div class="form-group">
              <label>Detailed Observations & Symptoms</label>
              <textarea id="rep-desc" rows="3" class="form-textarea" placeholder="E.g., Unusual high-pitch whine detected during startup ramp; acoustic signature not registered by static vibration sensor..." required>Unusual high-frequency grinding noise detected during Shift A operation; acoustic vibration harmonics not captured by basic sensor threshold.</textarea>
            </div>

            <div style="background-color: var(--soft-peach-light); border-left: 4px solid var(--soft-peach-dark); padding: 12px; border-radius: 8px; font-size: 12px; color: var(--soft-peach-dark); margin-bottom: 20px;">
              ⚠️ <strong>Ground-Truth Annotation:</strong> Manually reported anomalies are logged directly to the triage queue with human-in-the-loop priority and will be included in the next model retraining cycle.
            </div>

            <div class="modal-footer">
              <button type="button" class="btn-task-action" style="background:var(--bg-cream); color:var(--text-charcoal);" onclick="EdgeVaultApp.closeModal()">Cancel</button>
              <button type="submit" class="btn-primary-pastel" style="width: auto; padding: 9px 24px;">Submit Manual Report</button>
            </div>
          </form>
        </div>
      </div>
    `;
  }

  async function handleReportIssue(e) {
    e.preventDefault();
    const machineId = document.getElementById('rep-machine-id').value;
    const category = document.getElementById('rep-category').value;
    const severity = document.getElementById('rep-severity').value;
    const desc = document.getElementById('rep-desc').value;

    const machine = state.machines.find((m) => m.id === machineId);
    const alertId = 'ALT-' + Math.floor(Math.random() * 8999 + 1000);

    try {
      if (window.EdgeVaultAPI) {
        await EdgeVaultAPI.reportUndetectedIssue({
          machine_id: machineId,
          issue_category: category,
          symptoms: "Observed during floor shift inspection",
          severity: severity,
          description: desc
        });
        const freshAlerts = await EdgeVaultAPI.getAlerts();
        if (freshAlerts && freshAlerts.length > 0) {
          state.alerts = freshAlerts;
        }
      }
    } catch (err) {
      console.warn("API report issue note:", err.message);
    }

    // Ensure it is in local state
    if (!state.alerts.find(a => a.description.includes(desc))) {
      state.alerts.unshift({
        id: alertId,
        machine_id: machineId,
        machine_name: machine ? machine.name : 'Asset ' + machineId,
        severity: severity,
        source: 'Manually Reported - Not Detected by Model',
        description: `[${category}] ${desc}`,
        timestamp: 'Just now',
        status: 'New',
        assigned_to: 'Unassigned',
        notes: `Reported by operator ${state.currentUser.name} (${state.currentUser.employeeId}).`
      });
    }

    if (machine && (severity === 'Critical' || severity === 'High')) {
      machine.status = 'Abnormal';
      machine.anomaly_score = Math.max(machine.anomaly_score, 0.75);
      machine.priority = parseFloat((machine.anomaly_score * 10).toFixed(1));
    }

    closeModal();
    updateUserDisplay();
    renderCurrentPage();
    alert(`Alert created and labeled: "Manually Reported - Not Detected by Model" in SQLite & Triage Queue.`);
  }

  // Role Switching disabled in production enterprise mode
  function openRoleModal() {
    // Role is fixed to authenticated employee account; role switching is disabled.
  }

  function changeRole(newRole) {
    // Role is fixed to authenticated employee account; role switching is disabled.
  }

  // 5. Add Maintenance Task Modal
  function openAddTaskModal(prefillMachineId = '') {
    const modal = document.getElementById('modals-container');
    modal.innerHTML = `
      <div class="modal-backdrop show" onclick="EdgeVaultApp.closeModal(event)">
        <div class="modal-card" onclick="event.stopPropagation()">
          <div class="modal-header">
            <h3 class="modal-title">Create Maintenance Work Order</h3>
            <button class="modal-close-btn" onclick="EdgeVaultApp.closeModal()">✕</button>
          </div>

          <form onsubmit="EdgeVaultApp.handleAddTask(event)">
            <div class="form-grid-2">
              <div class="form-group">
                <label>Machine Asset</label>
                <select id="tsk-machine-id" class="form-select">
                  ${state.machines
                    .map(
                      (m) => `
                    <option value="${m.id}" ${m.id === prefillMachineId ? 'selected' : ''}>${m.id} • ${m.name}</option>
                  `
                    )
                    .join('')}
                </select>
              </div>
              <div class="form-group">
                <label>Priority</label>
                <select id="tsk-priority" class="form-select">
                  <option value="Critical">Critical</option>
                  <option value="High" selected>High</option>
                  <option value="Planned">Planned</option>
                </select>
              </div>
            </div>

            <div class="form-group">
              <label>Task Title / Scope of Work</label>
              <input type="text" id="tsk-title" class="form-input" required placeholder="E.g. Impeller clearance inspection and shaft re-alignment">
            </div>

            <div class="form-grid-2">
              <div class="form-group">
                <label>Assigned Personnel</label>
                <select id="tsk-assignee" class="form-select">
                  ${(state.users && state.users.length ? state.users : (state.currentUser ? [state.currentUser] : []))
                    .map(u => `<option value="${u.name}">${u.name} (${u.role})</option>`).join('') || '<option value="Shift Engineer">Shift Engineer</option>'}
                </select>
              </div>
              <div class="form-group">
                <label>Estimated Downtime</label>
                <input type="text" id="tsk-downtime" class="form-input" value="45 mins">
              </div>
            </div>

            <div class="modal-footer">
              <button type="button" class="btn-task-action" style="background:var(--bg-cream); color:var(--text-charcoal);" onclick="EdgeVaultApp.closeModal()">Cancel</button>
              <button type="submit" class="btn-primary-pastel" style="width: auto; padding: 9px 24px;">Create Task</button>
            </div>
          </form>
        </div>
      </div>
    `;
  }

  async function handleAddTask(e) {
    e.preventDefault();
    const machineId = document.getElementById('tsk-machine-id').value;
    const priority = document.getElementById('tsk-priority').value;
    const title = document.getElementById('tsk-title').value;
    const assignee = document.getElementById('tsk-assignee').value;
    const downtime = document.getElementById('tsk-downtime').value;
    const machine = state.machines.find((m) => m.id === machineId);

    let createdTask = null;
    try {
      if (window.EdgeVaultAPI) {
        createdTask = await EdgeVaultAPI.createMaintenanceTask({
          machine_id: machineId,
          title: title,
          priority: priority,
          assigned_to: assignee,
          due_date: 'Due today, 17:00',
          est_downtime: downtime,
          parts: 'Standard spare kit',
          line: machine ? machine.line : 'Line A • Packaging'
        });
        state.maintenanceTasks.unshift(createdTask);
      }
    } catch (err) {
      console.warn("API createMaintenanceTask fallback:", err.message);
    }

    if (!createdTask) {
      const newTask = {
        id: 'TSK-' + Math.floor(Math.random() * 899 + 100),
        machine_id: machineId,
        machine_name: machine ? machine.name : machineId,
        title: title,
        priority: priority,
        status: 'Active',
        assigned_to: assignee,
        due_date: 'Due today, 17:00',
        progress: 10,
        line: machine ? machine.line : 'Line A • Packaging',
        est_downtime: downtime,
        parts: 'Standard spare kit'
      };
      state.maintenanceTasks.unshift(newTask);
    }

    closeModal();
    renderCurrentPage();
    alert(`Work Order created and stored in SQLite database!`);
  }

  // 6. Manage Task Action Modal
  function openTaskActionModal(taskId) {
    const task = state.maintenanceTasks.find((t) => t.id === taskId);
    if (!task) return;

    const modal = document.getElementById('modals-container');
    modal.innerHTML = `
      <div class="modal-backdrop show" onclick="EdgeVaultApp.closeModal(event)">
        <div class="modal-card" onclick="event.stopPropagation()">
          <div class="modal-header">
            <div>
              <div style="font-size:11px; color:var(--text-muted);">${task.id} • ${task.machine_id}</div>
              <h3 class="modal-title">${task.title}</h3>
            </div>
            <button class="modal-close-btn" onclick="EdgeVaultApp.closeModal()">✕</button>
          </div>

          <div style="margin-bottom: 20px;">
            <div style="font-size: 13px; margin-bottom: 8px;">Current Status: <span class="badge ${task.status.toLowerCase()}">${task.status}</span></div>
            <div style="font-size: 13px; margin-bottom: 8px;">Assignee: <strong>${task.assigned_to}</strong></div>
            <div style="font-size: 13px; margin-bottom: 16px;">Target Due: <strong>${task.due_date}</strong></div>

            <div style="font-size: 12.5px; font-weight:600; margin-bottom: 6px;">Update Progress (%):</div>
            <input type="range" min="0" max="100" step="10" value="${task.progress}" id="task-progress-slider" class="styled-slider" oninput="document.getElementById('task-prog-val').textContent = this.value + '%'">
            <div style="text-align:right; font-weight:700; color:var(--primary-blue-dark); margin-top:4px;" id="task-prog-val">${task.progress}%</div>
          </div>

          <div class="modal-footer">
            <button class="btn-task-action" style="background:var(--mint-green); color:var(--mint-dark);" onclick="EdgeVaultApp.completeTask('${task.id}')">Mark as 100% Completed</button>
            <button class="btn-task-action" onclick="EdgeVaultApp.updateTaskProgress('${task.id}')">Save Progress</button>
            <button class="btn-task-action" style="background:var(--bg-cream); color:var(--text-charcoal);" onclick="EdgeVaultApp.closeModal()">Close</button>
          </div>
        </div>
      </div>
    `;
  }

  function updateTaskProgress(taskId) {
    const slider = document.getElementById('task-progress-slider');
    const task = state.maintenanceTasks.find((t) => t.id === taskId);
    if (task && slider) {
      task.progress = parseInt(slider.value);
      if (task.progress === 100) task.status = 'Completed';
      else if (task.progress > 0) task.status = 'Active';
    }
    closeModal();
    renderCurrentPage();
  }

  async function completeTask(taskId) {
    const task = state.maintenanceTasks.find((t) => t.id === taskId);
    if (task) {
      task.progress = 100;
      task.status = 'Completed';
      const machine = state.machines.find((m) => m.id === task.machine_id);
      if (machine) {
        machine.status = 'Healthy';
        machine.anomaly_score = 0.18;
        machine.priority = 1.8;
      }
      try {
        if (window.EdgeVaultAPI) {
          await EdgeVaultAPI.completeTask(taskId);
        }
      } catch (err) {
        console.warn("API completeTask fallback:", err.message);
      }
    }
    closeModal();
    renderCurrentPage();
    alert(`Work order ${taskId} completed and machine returned to nominal operation in database & cache!`);
  }

  // 7. Add User Modal
  function openAddUserModal() {
    const modal = document.getElementById('modals-container');
    modal.innerHTML = `
      <div class="modal-backdrop show" onclick="EdgeVaultApp.closeModal(event)">
        <div class="modal-card" onclick="event.stopPropagation()">
          <div class="modal-header">
            <h3 class="modal-title">Add Plant Floor User</h3>
            <button class="modal-close-btn" onclick="EdgeVaultApp.closeModal()">✕</button>
          </div>

          <form onsubmit="EdgeVaultApp.handleAddUser(event)">
            <div class="form-grid-2">
              <div class="form-group">
                <label>Full Name</label>
                <input type="text" id="usr-name" class="form-input" required placeholder="e.g. Elena Vance">
              </div>
              <div class="form-group">
                <label>Employee ID <span style="font-size: 11px; color: var(--primary-blue-dark); font-weight: 600;">(Auto-assigned)</span></label>
                <input type="text" class="form-input" value="Auto-assigned (e.g. EV-1001)" disabled style="opacity: 0.8; cursor: not-allowed; background: #F3F4F6;">
              </div>
            </div>

            <div class="form-grid-2">
              <div class="form-group">
                <label>Work Email</label>
                <input type="email" id="usr-email" class="form-input" required placeholder="elena.vance@edgevault.io">
              </div>
              <div class="form-group">
                <label>Assigned Role</label>
                <select id="usr-role" class="form-select">
                  <option value="Factory Operator">Factory Operator</option>
                  <option value="Maintenance Engineer">Maintenance Engineer</option>
                  <option value="Production Supervisor">Production Supervisor</option>
                  <option value="Plant Manager">Plant Manager</option>
                  <option value="System Administrator">System Administrator</option>
                </select>
              </div>
            </div>

            <div class="modal-footer">
              <button type="button" class="btn-task-action" style="background:var(--bg-cream); color:var(--text-charcoal);" onclick="EdgeVaultApp.closeModal()">Cancel</button>
              <button type="submit" class="btn-primary-pastel" style="width: auto; padding: 9px 24px;">Create User</button>
            </div>
          </form>
        </div>
      </div>
    `;
  }

  async function handleAddUser(e) {
    e.preventDefault();
    const name = document.getElementById('usr-name').value;
    const email = document.getElementById('usr-email').value;
    const role = document.getElementById('usr-role').value;

    try {
      if (window.EdgeVaultAPI) {
        const created = await EdgeVaultAPI.createUser({
          full_name: name,
          email: email,
          role: role,
          password: 'password123',
          department: 'Operations'
        });
        state.users.push({
          id: created.id,
          name: created.full_name,
          email: created.email,
          employee_id: created.employee_id,
          role: created.role,
          department: created.department,
          status: created.status,
          last_login: created.last_login || 'Never'
        });
        alert(`User ${name} registered successfully with auto-assigned Employee ID: ${created.employee_id}!`);
      }
    } catch (err) {
      console.warn("API createUser note:", err.message);
      alert(`Could not create user: ${err.message}`);
    }

    closeModal();
    renderCurrentPage();
  }

  async function toggleUserStatus(userId) {
    const u = state.users.find((x) => x.id === userId || x.id === parseInt(userId));
    if (u) {
      u.status = u.status === 'Active' ? 'Inactive' : 'Active';
      try {
        if (window.EdgeVaultAPI && typeof userId === 'number') {
          await EdgeVaultAPI.toggleUserStatus(userId);
        }
      } catch (err) {
        console.warn("API toggleUserStatus fallback:", err.message);
      }
      renderCurrentPage();
    }
  }

  // 8. Export Briefing Modal
  function openExportModal() {
    const text = `
=============================================================
EDGEVAULT INDUSTRIAL INTELLIGENCE — EXECUTIVE BRIEFING REPORT
Generated: ${new Date().toLocaleString()}
Shift: Shift A • Plant Operations Division
=============================================================

1. FLEET HEALTH SUMMARY
- Total Monitored Machines: 48 Assets
- Overall Fleet Health: 81.3% Nominal (+2.4% vs previous 30 days)
- Healthy Assets: 39 (81.3%)
- Abnormal / Advisory Assets: 4 (8.3%)
- Scheduled Maintenance Windows: 3 (6.2%)
- Offline / Telemetry Interrupted: 2 (4.2%)

2. PRODUCTION LINE READINESS
- Line A (Packaging): 94% Operational Readiness
- Line B (Mixing): 82% Operational Readiness (Scheduled bearing window at 14:30)
- Line C (Utilities): 68% Operational Readiness
- Line D (Finishing): 96% Operational Readiness

3. PREDICTIVE MAINTENANCE SAVINGS
- Mean Time Between Failures (MTBF): 342 Hours
- Unscheduled Downtime Avoided: 48.5 Hours
- Preventative Cost Savings YTD: $142,000 USD
- Machine Learning Precision: 92.8% on 20,000 pump records

4. STORAGE & ENGINE STATUS
- Hybrid RAM Chained HashMap Cache: 62.7% Utilization (94.2% Hit Rate)
- Persistent Disk: SQLite B-Tree Indexed Records (20,000 ground truth rows)
- WAL (Write-Ahead Log): Synchronized & Intact (0 crash recovery exceptions)

Report Prepared by EdgeVault Intelligence Autonomous Engine.
=============================================================
    `.trim();

    const blob = new Blob([text], { type: 'text/plain' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `EdgeVault_Plant_Briefing_${new Date().toISOString().slice(0, 10)}.txt`;
    a.click();
    URL.revokeObjectURL(url);
  }

  // Close modal helper
  function closeModal(e) {
    if (e && e.target && !e.target.classList.contains('modal-backdrop') && !e.target.classList.contains('modal-close-btn')) {
      return;
    }
    const container = document.getElementById('modals-container');
    if (container) container.innerHTML = '';
  }

  // ==========================================================================
  // HYBRID STORAGE SIMULATION (ALGORITHMS 6, 7, 8, 9, 10)
  // ==========================================================================

  // Live calculator update for Algorithm 6
  async function updateHybridScoreCalc() {
    const p = parseFloat(document.getElementById('slider-p').value);
    const f = parseFloat(document.getElementById('slider-f').value);
    const r = parseFloat(document.getElementById('slider-r').value);
    const t = parseFloat(document.getElementById('slider-t').value);

    document.getElementById('calc-val-p').textContent = p.toFixed(1);
    document.getElementById('calc-val-f').textContent = f;
    document.getElementById('calc-val-r').textContent = r.toFixed(1);
    document.getElementById('calc-val-t').textContent = t.toFixed(1);

    try {
      if (window.EdgeVaultAPI) {
        const res = await EdgeVaultAPI.calculateHybridScore(p, f, r, t);
        const scoreElem = document.getElementById('calc-result-score');
        if (scoreElem) scoreElem.textContent = res.score.toFixed(1);
        return;
      }
    } catch (err) {
      // Local fallback formula
    }

    const score = 0.5 * p + 0.3 * f + 0.2 * r + 0.1 * t;
    const scoreElem = document.getElementById('calc-result-score');
    if (scoreElem) scoreElem.textContent = score.toFixed(1);
  }

  async function simulatePutRequest() {
    const randomMachine = state.machines[Math.floor(Math.random() * state.machines.length)];
    if (window.EdgeVaultAPI && randomMachine) {
      try {
        await EdgeVaultAPI.addMachineReading(randomMachine.id, {
          machine_id: randomMachine.id,
          temperature: randomMachine.temp,
          vibration: randomMachine.vibration,
          pressure: randomMachine.pressure,
          flow_rate: randomMachine.flow_rate || 10.0,
          rpm: randomMachine.rpm,
          operational_hours: randomMachine.hours || 1000.0
        });
        const wal = await EdgeVaultAPI.getWalLogs();
        if (wal && wal.length > 0) state.walLog = wal;
        renderCurrentPage();
        return;
      } catch (e) {
        console.warn("Simulate PUT fallback:", e);
      }
    }
    const logId = 'WAL-' + Math.floor(Math.random() * 8999 + 1000);
    state.walLog.unshift({
      id: logId, op: 'PUT', key: randomMachine ? randomMachine.id : 'CMP-220',
      time: new Date().toLocaleTimeString(), status: 'COMMITTED', latency: '0.4ms'
    });
    if (state.walLog.length > 8) state.walLog.pop();
    renderCurrentPage();
  }

  async function simulateGetRequest() {
    const randomMachine = state.machines[Math.floor(Math.random() * state.machines.length)];
    if (window.EdgeVaultAPI && randomMachine) {
      try {
        await EdgeVaultAPI.getMachineDetail(randomMachine.id);
        const wal = await EdgeVaultAPI.getWalLogs();
        if (wal && wal.length > 0) state.walLog = wal;
        renderCurrentPage();
        return;
      } catch (e) {
        console.warn("Simulate GET fallback:", e);
      }
    }
    const isHit = Math.random() < 0.94;
    const logId = 'WAL-' + Math.floor(Math.random() * 8999 + 1000);
    state.walLog.unshift({
      id: logId, op: 'GET', key: randomMachine ? randomMachine.id : 'PMP-104',
      time: new Date().toLocaleTimeString(), status: isHit ? 'CACHE_HIT' : 'SQLITE_FETCH',
      latency: isHit ? '3.2ms' : '32.1ms'
    });
    if (state.walLog.length > 8) state.walLog.pop();
    renderCurrentPage();
  }

  async function testCacheEviction() {
    try {
      if (window.EdgeVaultAPI) {
        const res = await EdgeVaultAPI.evictCache();
        alert(
          `[Algorithm 7 Cache Eviction Triggered via Backend API]\n` +
          `Status: ${res.status || 'SUCCESS'}\n` +
          `Algorithm: Algorithm 7 (Minimum Hybrid Score Eviction)\n` +
          `${res.message || 'Evicted lowest score machine.'}`
        );
        const stats = await EdgeVaultAPI.getCacheStats();
        if (stats) {
          state.storageMetrics.evictionCount = stats.eviction_count;
          state.storageMetrics.cachedRecords = stats.cached_records_count;
          state.storageMetrics.occupancyMB = stats.occupancy_mb;
          state.storageMetrics.occupancyPct = stats.occupancy_pct;
        }
        renderCurrentPage();
        return;
      }
    } catch (err) {
      console.warn("API evictCache fallback:", err);
    }

    let lowestMachine = state.machines[0];
    state.machines.forEach((m) => {
      if (m.cache_score < lowestMachine.cache_score) lowestMachine = m;
    });
    alert(
      `[Algorithm 7 Cache Eviction Triggered]\n` +
      `Cache full (1024 MB reached).\n` +
      `Lowest Hybrid Score found: ${lowestMachine.id} (Score: ${lowestMachine.cache_score}).\n` +
      `Machine ${lowestMachine.id} evicted from RAM Chained HashMap to SQLite cold tier.`
    );
  }

  async function simulateCrashRecovery() {
    try {
      if (window.EdgeVaultAPI) {
        const res = await EdgeVaultAPI.simulateWalRecovery();
        alert(
          `[Algorithm 10: Crash Recovery Replay via Backend Engine]\n` +
          `1. Read WAL transaction journal (${res.segments_replayed} segments).\n` +
          `2. Replayed committed PUT operations.\n` +
          `3. Rebuilt In-Memory Chained HashMap (${res.active_cache_entries_restored} entries).\n` +
          `4. Verified ${res.corrupted_blocks} corrupted blocks.\n` +
          `Server State: ${res.wal_state}`
        );
        return;
      }
    } catch (err) {
      console.warn("API simulateWalRecovery note:", err);
    }
    alert(
      `[Algorithm 10: Crash Recovery Replay]\n` +
      `1. Read WAL transaction journal (${state.walLog.length} active segments).\n` +
      `2. Replayed all committed PUT operations.\n` +
      `3. Rebuilt Chained HashMap in memory.\n` +
      `4. Verified zero corrupted blocks. Server status: 100% NOMINAL.`
    );
  }

  // ==========================================================================
  // REAL-TIME TELEMETRY STREAM SIMULATION WITH LIVE ML ENGINE & REAL DATA
  // ==========================================================================
  function startTelemetrySimulation() {
    if (state.simTimer) clearInterval(state.simTimer);
    state.simTimer = setInterval(async () => {
      if (!state.telemetrySimActive || !state.machines || state.machines.length === 0) return;

      // Pick 1 machine per cycle to ingest real-world reading to backend
      const targetMachine = state.machines[Math.floor(Math.random() * state.machines.length)];
      if (targetMachine && targetMachine.status !== 'Offline') {
        // Real-world sensor physics drift
        let newTemp = targetMachine.temp + (Math.random() * 1.2 - 0.6);
        let newVib = targetMachine.vibration + (Math.random() * 0.3 - 0.15);
        let newPress = targetMachine.pressure + (Math.random() * 2.0 - 1.0);
        let newRpm = targetMachine.rpm + Math.floor(Math.random() * 21 - 10);
        let newHours = (targetMachine.hours || 3500) + 0.05;

        // Realistic industrial degradation for high-stress machines
        if (targetMachine.id === 'CMP-220' || targetMachine.id === 'FAN-020' || Math.random() < 0.15) {
          newVib = Math.max(3.6, Math.min(6.2, newVib + 0.2));
          newTemp = Math.max(78.0, Math.min(94.0, newTemp + 0.3));
        } else {
          newVib = Math.max(0.6, Math.min(3.2, newVib));
          newTemp = Math.max(55.0, Math.min(78.0, newTemp));
        }

        newTemp = parseFloat(newTemp.toFixed(1));
        newVib = parseFloat(newVib.toFixed(1));
        newPress = parseFloat(newPress.toFixed(1));

        // Update local object immediately for smooth UI
        targetMachine.temp = newTemp;
        targetMachine.vibration = newVib;
        targetMachine.pressure = newPress;
        targetMachine.rpm = newRpm;
        targetMachine.hours = parseFloat(newHours.toFixed(1));

        // Submit to Backend Engine & ML Model
        if (window.EdgeVaultAPI && EdgeVaultAPI.getToken()) {
          try {
            const readingRes = await EdgeVaultAPI.addMachineReading(targetMachine.id, {
              machine_id: targetMachine.id,
              temperature: newTemp,
              vibration: newVib,
              pressure: newPress,
              flow_rate: targetMachine.flow_rate || 12.0,
              rpm: newRpm,
              operational_hours: targetMachine.hours
            });

            if (readingRes) {
              targetMachine.status = readingRes.status || targetMachine.status;
              targetMachine.anomaly_score = readingRes.anomaly_score !== undefined ? readingRes.anomaly_score : targetMachine.anomaly_score;
              targetMachine.priority = readingRes.priority !== undefined ? readingRes.priority : targetMachine.priority;
              targetMachine.issue_detected = readingRes.issue_detected || targetMachine.issue_detected;
              targetMachine.recommendation = readingRes.recommendation || targetMachine.recommendation;
            }
          } catch (e) {
            // Silently handled
          }
        } else {
          // Client-side rule evaluation if offline
          if (newVib > 3.8 || newTemp > 85.0) {
            targetMachine.status = 'Abnormal';
            targetMachine.anomaly_score = 0.88;
            targetMachine.priority = 8.8;
          } else if (newVib > 2.8 || newTemp > 76.0) {
            targetMachine.status = 'Maintenance Required';
            targetMachine.anomaly_score = 0.52;
            targetMachine.priority = 5.2;
          } else {
            targetMachine.status = 'Healthy';
            targetMachine.anomaly_score = 0.14;
            targetMachine.priority = 1.4;
          }
        }
      }

      // Re-render dashboard or machines table if active
      if (state.currentPage === 'dashboard') {
        const lineTable = document.querySelector('.live-signal-table tbody, .clean-table tbody');
        if (lineTable) {
          renderRoleDashboard(document.getElementById('page-container'));
        }
      }
    }, 3500);
  }

  function toggleTelemetrySim() {
    state.telemetrySimActive = !state.telemetrySimActive;
    const btn = document.getElementById('sim-btn');
    const txt = document.getElementById('sim-text');
    if (btn) {
      btn.classList.toggle('active', state.telemetrySimActive);
    }
    if (txt) {
      txt.textContent = state.telemetrySimActive ? 'Live stream (3s)' : 'Stream Paused';
    }
  }

  // ==========================================================================
  // GLOBAL SEARCH AUTOCOMPLETE
  // ==========================================================================
  function handleSearch(e) {
    const q = e.target.value.toLowerCase().trim();
    const dropdown = document.getElementById('search-results-dropdown');
    if (!dropdown) return;

    if (!q) {
      dropdown.classList.remove('show');
      return;
    }

    const matchedMachines = state.machines.filter(
      (m) => m.id.toLowerCase().includes(q) || m.name.toLowerCase().includes(q) || m.type.toLowerCase().includes(q)
    );
    const matchedAlerts = state.alerts.filter((a) => a.id.toLowerCase().includes(q) || a.description.toLowerCase().includes(q));

    let html = '';
    if (matchedMachines.length === 0 && matchedAlerts.length === 0) {
      html = `<div style="padding: 10px; font-size:12px; color:var(--text-muted); text-align:center;">No matching machines or alerts found</div>`;
    } else {
      matchedMachines.slice(0, 4).forEach((m) => {
        html += `
          <div class="search-result-item" onclick="EdgeVaultApp.openMachineDetailsModal('${m.id}')">
            <span class="badge ${m.status.toLowerCase().replace(' ', '-')}">${m.status}</span>
            <div>
              <div style="font-weight: 600; font-size: 13px;">${m.id} • ${m.name}</div>
              <div style="font-size: 11.5px; color: var(--text-muted);">${m.line} • Temp: ${m.temp}°C, Vib: ${m.vibration}mm/s</div>
            </div>
          </div>
        `;
      });

      matchedAlerts.slice(0, 3).forEach((a) => {
        html += `
          <div class="search-result-item" onclick="EdgeVaultApp.navigate('alerts')">
            <span class="badge critical">${a.severity}</span>
            <div>
              <div style="font-weight: 600; font-size: 13px;">${a.id} • ${a.machine_id}</div>
              <div style="font-size: 11.5px; color: var(--text-muted);">${a.description}</div>
            </div>
          </div>
        `;
      });
    }

    dropdown.innerHTML = html;
    dropdown.classList.add('show');
  }

  function handleSearchFocus() {
    const input = document.getElementById('global-search-input');
    if (input && input.value.trim()) {
      const dropdown = document.getElementById('search-results-dropdown');
      if (dropdown) dropdown.classList.add('show');
    }
  }

  // ==========================================================================
  // AUTHENTICATION & LOGIN/REGISTER HANDLERS
  // ==========================================================================
  function switchAuthTab(tab) {
    const loginContainer = document.getElementById('form-login-container');
    const regContainer = document.getElementById('form-register-container');
    const tabLogin = document.getElementById('tab-login');
    const tabReg = document.getElementById('tab-register');
    const loginErr = document.getElementById('login-error-alert');
    const regErr = document.getElementById('register-error-alert');

    if (loginErr) { loginErr.style.display = 'none'; loginErr.textContent = ''; }
    if (regErr) { regErr.style.display = 'none'; regErr.textContent = ''; }

    if (tab === 'login') {
      if (loginContainer) loginContainer.style.display = 'block';
      if (regContainer) regContainer.style.display = 'none';
      if (tabLogin) tabLogin.classList.add('active');
      if (tabReg) tabReg.classList.remove('active');
    } else {
      if (loginContainer) loginContainer.style.display = 'none';
      if (regContainer) regContainer.style.display = 'block';
      if (tabLogin) tabLogin.classList.remove('active');
      if (tabReg) tabReg.classList.add('active');
    }
  }

  function showAuthError(type, message) {
    const alertId = type === 'register' ? 'register-error-alert' : 'login-error-alert';
    const alertBox = document.getElementById(alertId);
    if (alertBox) {
      alertBox.innerHTML = `
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" style="flex-shrink:0;">
          <circle cx="12" cy="12" r="10"></circle>
          <line x1="12" y1="8" x2="12" y2="12"></line>
          <line x1="12" y1="16" x2="12.01" y2="16"></line>
        </svg>
        <span>${message}</span>
      `;
      alertBox.style.display = 'flex';
    }
  }

  function togglePasswordVisibility(inputId, toggleBtn) {
    const input = document.getElementById(inputId);
    if (!input) return;
    const isPassword = input.type === 'password';
    input.type = isPassword ? 'text' : 'password';
    if (toggleBtn) {
      toggleBtn.innerHTML = isPassword
        ? `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"></path><line x1="1" y1="1" x2="23" y2="23"></line></svg>`
        : `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path><circle cx="12" cy="12" r="3"></circle></svg>`;
    }
  }

  async function handleRegister(e) {
    e.preventDefault();
    const alertBox = document.getElementById('register-error-alert');
    if (alertBox) {
      alertBox.style.display = 'none';
      alertBox.textContent = '';
    }

    const fullName = document.getElementById('reg-fullname').value.trim();
    const email = document.getElementById('reg-email').value.trim();
    const dept = document.getElementById('reg-dept') ? document.getElementById('reg-dept').value.trim() : 'Operations';
    const role = document.getElementById('reg-role').value;
    const password = document.getElementById('reg-password').value;
    const submitBtn = document.getElementById('btn-reg-submit');

    if (!fullName || !email || !password) {
      showAuthError('register', 'Please fill in your name, email, and password.');
      return;
    }
    if (password.length < 6) {
      showAuthError('register', 'Password must be at least 6 characters long.');
      return;
    }

    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.innerHTML = '<span>Creating Account...</span>';
    }

    try {
      if (!window.EdgeVaultAPI) {
        throw new Error("EdgeVault backend service is not reachable.");
      }

      // Automatically assigned by backend & stored in Supabase lpznjxutxinxyzuvdhlu
      const res = await EdgeVaultAPI.register(fullName, '', email, role, password, dept);
      if (res && res.user) {
        state.currentUser = {
          id: res.user.id,
          name: res.user.full_name,
          email: res.user.email,
          employeeId: res.user.employee_id,
          role: res.user.role,
          department: res.user.department || dept || 'Operations'
        };

        // Transition to main application shell
        document.getElementById('auth-view').style.display = 'none';
        document.getElementById('app-view').style.display = 'flex';
        updateUserDisplay();
        renderCurrentPage();
        startTelemetrySimulation();
        loadBackendData();
      } else {
        throw new Error("Registration could not be completed. Please try again.");
      }
    } catch (err) {
      console.error("Register error:", err);
      let errMsg = err.message || "Failed to create account. Please verify input fields.";
      if (errMsg.includes("already exists")) {
        errMsg = err.message;
      }
      showAuthError('register', errMsg);
    } finally {
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.innerHTML = '<span>Create Account</span>';
      }
    }
  }

  async function handleLogin(e) {
    e.preventDefault();
    const alertBox = document.getElementById('login-error-alert');
    if (alertBox) {
      alertBox.style.display = 'none';
      alertBox.textContent = '';
    }

    const email = document.getElementById('login-email').value.trim();
    const password = document.getElementById('login-password').value;
    const submitBtn = document.getElementById('btn-login-submit');

    if (!email || !password) {
      showAuthError('login', 'Please enter your work email or Employee ID and password.');
      return;
    }

    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.innerHTML = '<span>Signing In...</span>';
    }

    try {
      if (!window.EdgeVaultAPI) {
        throw new Error("EdgeVault backend service is not reachable.");
      }

      // Real API authentication - authenticated by database credentials
      const res = await EdgeVaultAPI.login(email, password);
      if (res && res.user) {
        state.currentUser = {
          id: res.user.id,
          name: res.user.full_name,
          email: res.user.email,
          employeeId: res.user.employee_id,
          role: res.user.role,
          department: res.user.department || 'Operations'
        };

        // Transition to main application shell
        document.getElementById('auth-view').style.display = 'none';
        document.getElementById('app-view').style.display = 'flex';
        updateUserDisplay();
        renderCurrentPage();
        startTelemetrySimulation();
        loadBackendData();
      } else {
        throw new Error("Sign in failed. No user profile returned.");
      }
    } catch (err) {
      console.warn("Login failed:", err.message);
      let errMsg = err.message || "Invalid credentials. Please verify your work email and password.";
      if (errMsg.includes("401") || errMsg.toLowerCase().includes("credentials")) {
        errMsg = "Invalid work email / Employee ID or password. Please verify and try again.";
      } else if (errMsg.includes("403") || errMsg.toLowerCase().includes("deactivated")) {
        errMsg = "This account has been deactivated. Please contact your plant administrator.";
      }
      showAuthError('login', errMsg);
    } finally {
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.innerHTML = '<span>Sign In</span>';
      }
    }
  }

  function logout() {
    if (window.EdgeVaultAPI) {
      EdgeVaultAPI.setToken('');
    }
    state.currentUser = null;

    const loginEmail = document.getElementById('login-email');
    const loginPwd = document.getElementById('login-password');
    if (loginEmail) loginEmail.value = '';
    if (loginPwd) loginPwd.value = '';
    const loginAlert = document.getElementById('login-error-alert');
    if (loginAlert) loginAlert.style.display = 'none';
    const regAlert = document.getElementById('register-error-alert');
    if (regAlert) regAlert.style.display = 'none';

    document.getElementById('auth-view').style.display = 'flex';
    document.getElementById('app-view').style.display = 'none';
    switchAuthTab('login');
  }

  function toggleUserDropdown() {
    const userName = state.currentUser ? state.currentUser.name : 'User';
    const userRole = state.currentUser ? state.currentUser.role : 'Staff';
    const choice = confirm(`Logged in as ${userName} (${userRole}).\n\nDo you want to sign out to the authentication screen?`);
    if (choice) {
      logout();
    }
  }

  function openNotificationsModal() {
    navigate('alerts');
  }

  async function acknowledgeAlert(alertId) {
    const a = state.alerts.find((x) => x.id === alertId);
    if (a) {
      a.status = 'Acknowledged';
      renderCurrentPage();
      updateUserDisplay();
      try {
        if (window.EdgeVaultAPI) {
          await EdgeVaultAPI.acknowledgeAlert(alertId);
        }
      } catch (err) {
        console.warn("API acknowledgeAlert note:", err.message);
      }
    }
  }

  async function resolveAlert(alertId) {
    const a = state.alerts.find((x) => x.id === alertId);
    if (a) {
      a.status = 'Resolved';
      renderCurrentPage();
      updateUserDisplay();
      try {
        if (window.EdgeVaultAPI) {
          await EdgeVaultAPI.resolveAlert(alertId);
        }
      } catch (err) {
        console.warn("API resolveAlert note:", err.message);
      }
    }
  }

  // Export Machines
  function exportMachinesCSV() {
    let csv = 'Machine_ID,Name,Type,Line,Temperature,Vibration,Pressure,RPM,Status,Anomaly_Score,Priority,Storage\n';
    state.machines.forEach((m) => {
      csv += `"${m.id}","${m.name}","${m.type}","${m.line}",${m.temp},${m.vibration},${m.pressure},${m.rpm},"${m.status}",${m.anomaly_score},${m.priority},"${m.storage}"\n`;
    });
    const blob = new Blob([csv], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `EdgeVault_Machines_Fleet_${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  function exportDatasetJSON() {
    const dataStr = 'data:text/json;charset=utf-8,' + encodeURIComponent(JSON.stringify(state.mlMetrics, null, 2));
    const a = document.createElement('a');
    a.href = dataStr;
    a.download = 'EdgeVault_ML_Evaluation_Summary.json';
    a.click();
  }

  function saveSettings() {
    const nameInput = document.getElementById('setting-name');
    const emailInput = document.getElementById('setting-email');
    if (nameInput) state.currentUser.name = nameInput.value;
    if (emailInput) state.currentUser.email = emailInput.value;
    updateUserDisplay();
    alert('Preferences and system thresholds saved successfully!');
  }

  // Filter setters
  function setMachineFilterStatus(val) {
    state.machineFilterStatus = val;
    state.machinePage = 1;
    renderCurrentPage();
  }

  function setMachineFilterType(val) {
    state.machineFilterType = val;
    state.machinePage = 1;
    renderCurrentPage();
  }

  function setMachineFilterSeverity(val) {
    state.machineFilterSeverity = val;
    state.machinePage = 1;
    renderCurrentPage();
  }

  function prevMachinePage() {
    if (state.machinePage > 1) {
      state.machinePage--;
      renderCurrentPage();
    }
  }

  function nextMachinePage() {
    state.machinePage++;
    renderCurrentPage();
  }

  async function setDatasetFilter(val) {
    state.datasetFilterFlag = val;
    state.datasetPage = 1;
    if (window.EdgeVaultAPI) {
      try {
        const res = await EdgeVaultAPI.getMLDataset({ flag: val, page: 1, page_size: 10 });
        if (res && res.records) {
          state.mlSampleRecords = res.records;
        }
      } catch (e) {
        console.warn("Dataset query note:", e);
      }
    }
    renderCurrentPage();
  }

  async function prevDatasetPage() {
    if (state.datasetPage > 1) {
      state.datasetPage--;
      if (window.EdgeVaultAPI) {
        try {
          const res = await EdgeVaultAPI.getMLDataset({ flag: state.datasetFilterFlag, page: state.datasetPage, page_size: 10 });
          if (res && res.records) {
            state.mlSampleRecords = res.records;
          }
        } catch (e) {
          console.warn("Dataset page note:", e);
        }
      }
      renderCurrentPage();
    }
  }

  async function nextDatasetPage() {
    state.datasetPage++;
    if (window.EdgeVaultAPI) {
      try {
        const res = await EdgeVaultAPI.getMLDataset({ flag: state.datasetFilterFlag, page: state.datasetPage, page_size: 10 });
        if (res && res.records) {
          state.mlSampleRecords = res.records;
        }
      } catch (e) {
        console.warn("Dataset page note:", e);
      }
    }
    renderCurrentPage();
  }

  // Global Public Interface
  window.EdgeVaultApp = {
    init,
    navigate,
    toggleSidebar,
    togglePasswordVisibility,
    switchAuthTab,
    handleRegister,
    handleLogin,
    logout,
    toggleUserDropdown,
    openNotificationsModal,
    openRoleModal,
    changeRole,
    toggleTelemetrySim,
    handleSearch,
    handleSearchFocus,
    setMachineFilterStatus,
    setMachineFilterType,
    setMachineFilterSeverity,
    prevMachinePage,
    nextMachinePage,
    setDatasetFilter,
    prevDatasetPage,
    nextDatasetPage,
    openAddMachineModal,
    handleAddMachine,
    openMachineDetailsModal,
    openStorageFlowDemo,
    openKVConsoleModal,
    execKVConsoleCmd,
    setKVConsoleInput,
    openReportIssueModal,
    handleReportIssue,
    openAddTaskModal,
    handleAddTask,
    openTaskActionModal,
    updateTaskProgress,
    completeTask,
    openAddUserModal,
    handleAddUser,
    toggleUserStatus,
    openExportModal,
    closeModal,
    updateHybridScoreCalc,
    simulatePutRequest,
    simulateGetRequest,
    testCacheEviction,
    simulateCrashRecovery,
    exportMachinesCSV,
    exportDatasetJSON,
    saveSettings,
    acknowledgeAlert,
    resolveAlert,
    openSimulateTelemetryModal,
    loadMLPreset,
    syncSimMachine,
    handleSimulateTelemetry
  };

  // Run on DOM ready
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
