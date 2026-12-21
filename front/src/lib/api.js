// Клиент REST API бэкенда erik.
// Личность по устройству: X-Device-Id + Bearer-токен (см. useSessionStore).

const BASE = process.env.REACT_APP_API_URL || 'http://localhost:5000/api';

// Держатель авторизации — заполняется из useSessionStore, чтобы не было
// циклического импорта (store → api → store).
let _auth = { token: null, deviceId: null, refreshToken: null };
export function setAuth(patch) {
  _auth = { ..._auth, ...patch };
}
export function getAuth() {
  return _auth;
}

// Колбэк для проброса обновлённого access-токена в стор сессии (без цикл. импорта).
let _onAuthRefresh = null;
export function onAuthRefresh(cb) {
  _onAuthRefresh = cb;
}

let _refreshing = null; // общий in-flight refresh, чтобы не гонять его параллельно

async function request(path, opts = {}) {
  const { method = 'GET', body, auth = true, bearer, _retry = false, responseType } = opts;
  const headers = {};
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (_auth.deviceId) headers['X-Device-Id'] = _auth.deviceId;
  // bearer перебивает device-токен — нужно для /auth/refresh (там шлём refresh-токен).
  const token = bearer || _auth.token;
  if (auth && token) headers['Authorization'] = 'Bearer ' + token;

  const res = await fetch(BASE + path, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  if (res.status === 204) return null;
  if (res.ok && responseType === 'blob') return res.blob();
  let data = null;
  try {
    data = await res.json();
  } catch (_) {
    /* пустое тело */
  }
  if (!res.ok) {
    // Истёк access → один раз пробуем обновить его по refresh-токену и повторить.
    if (res.status === 401 && auth && !bearer && !_retry && _auth.refreshToken && path !== '/auth/refresh') {
      try {
        if (!_refreshing) _refreshing = api.refresh(_auth.refreshToken).finally(() => { _refreshing = null; });
        const r = await _refreshing;
        if (r && r.access_token) {
          _auth.token = r.access_token;
          _auth.refreshToken = r.refresh_token || null;
          if (_onAuthRefresh) _onAuthRefresh(r.access_token, r.refresh_token || null);
          return request(path, { ...opts, _retry: true });
        }
      } catch (_) {
        /* refresh не удался — пробрасываем исходную 401 */
      }
    }
    const err = new Error((data && data.error) || res.statusText || 'Ошибка запроса');
    err.status = res.status;
    err.data = data;
    throw err;
  }
  return data;
}

export const api = {
  oauthProviders: () => request('/auth/oauth/providers', { auth: false }),
  oauthStartUrl: (challenge) => `${BASE}/auth/oauth/google/start?challenge=${encodeURIComponent(challenge)}`,
  oauthExchange: (payload) => request('/auth/oauth/exchange', { method: 'POST', body: payload, auth: false }),
  applicationDetails: (kind, id) => request(`/application-data/${kind}/${id}`),
  saveApplicationDetails: (kind, id, applicationDetails) => request(`/application-data/${kind}/${id}`, { method: 'PATCH', body: { applicationDetails } }),
  reviewHistory: (kind, id) => request(`/admin/application-data/${kind}/${id}/history`),
  applicationDataStats: () => request('/admin/application-data/stats'),
  exportApplicationData: (trainingOnly = false) => request(`/admin/application-data/export?trainingOnly=${trainingOnly ? 1 : 0}`, { responseType: 'blob' }),
  universities: () => request('/universities'),
  university: (id) => request(`/universities/${id}`),
  saveUniversity: (id, body) => request(id ? `/universities/${id}` : '/universities', { method: id ? 'PUT' : 'POST', body }),
  joinUniversity: (id, body) => request(`/universities/${id}/membership`, { method: 'POST', body }),
  universityMemberships: (id) => request(`/universities/${id}/memberships`),
  decideUniversityMembership: (id, body) => request(`/university-memberships/${id}/decision`, { method: 'POST', body }),
  studentCard: (id) => request(`/university-memberships/${id}/student-card`, { responseType: 'blob' }),
  universityMicrosoftStart: (id) => request(`/universities/${id}/microsoft/start`, { method: 'POST', body: {} }),
  legal: () => request('/legal', { auth: false }),
  // сессия / профиль
  session: (payload) => request('/session', { method: 'POST', body: payload }),
  logout: () => request('/logout', { method: 'POST' }),
  me: () => request('/me'),
  updateMe: (patch) => request('/me', { method: 'PATCH', body: patch }),

  // сборы (координатор)
  createGathering: (body) => request('/gatherings', { method: 'POST', body }),
  getGathering: (id) => request(`/gatherings/${id}`),
  attendanceQr: (id) => request(`/gatherings/${id}/checkin/qr`, { method: 'POST' }),
  previewAttendance: (id, token) => request(`/gatherings/${id}/checkin/preview`, { method: 'POST', body: { token } }),
  confirmAttendance: (id, token) => request(`/gatherings/${id}/checkin/confirm`, { method: 'POST', body: { token } }),
  // Прогноз явки. Источник — обученная модель, формула включается только при её
  // недоступности (и тогда это видно в поле source). ?source=formula — принудительно
  // фолбэком, чтобы показать разницу на одних и тех же данных.
  forecast: (id, source) => request(`/gatherings/${id}/forecast${source ? `?source=${source}` : ''}`),
  mlForecast: (id) => request(`/gatherings/${id}/ml-forecast`),
  forecastQuality: () => request('/forecast/quality', { auth: false }),
  poll: (id, since) => request(`/gatherings/${id}/poll?since=${since}`),
  patchGathering: (id, body) => request(`/gatherings/${id}`, { method: 'PATCH', body }),
  deleteGathering: (id) => request(`/gatherings/${id}`, { method: 'DELETE' }),
  finalize: (id) => request(`/gatherings/${id}/finalize`, { method: 'POST' }),
  share: (id) => request(`/gatherings/${id}/share`),
  myGatherings: () => request('/gatherings/mine'),
  resubmitGathering: (id) => request(`/gatherings/${id}/resubmit`, { method: 'POST' }), // только владелец: отклонённый сбор → на повторную модерацию

  // роли волонтёров на сборе
  gatheringRoles: (id) => request(`/gatherings/${id}/roles`),
  // Заменяет НАБОР целиком. force=true нужен, чтобы удалить роль, на которую уже
  // записались: без него бэк отдаёт 409 со списком conflicts (спрашиваем подтверждение).
  setGatheringRoles: (id, roles, force = false) =>
    request(`/gatherings/${id}/roles`, { method: 'PUT', body: { roles, force } }),
  setParticipantRole: (id, pid, roleId) =>
    request(`/gatherings/${id}/participants/${pid}/role`, { method: 'PUT', body: { roleId } }),

  // ростер (координатор)
  setAnswer: (id, pid, answer) =>
    request(`/gatherings/${id}/participants/${pid}`, { method: 'PATCH', body: { answer } }),
  removeParticipant: (id, pid) =>
    request(`/gatherings/${id}/participants/${pid}`, { method: 'DELETE' }),
  addGuest: (id, body) => request(`/gatherings/${id}/participants`, { method: 'POST', body }),

  // отметка явки
  setPresence: (id, pid, present, clientMarkId) =>
    request(`/gatherings/${id}/participants/${pid}/presence`, {
      method: 'PUT',
      body: { present, clientMarkId },
    }),
  presenceBatch: (id, ops, baseRevision) =>
    request(`/gatherings/${id}/presence/batch`, { method: 'POST', body: { ops, baseRevision } }),

  // участник
  guestView: (code) => request(`/g/${code}`),
  getRsvp: (code) => request(`/g/${code}/rsvp`),
  putRsvp: (code, answer, extra = {}) =>
    request(`/g/${code}/rsvp`, { method: 'PUT', body: { answer, ...extra } }),

  // напоминания и уведомления (P1)
  remind: (id, body) => request(`/gatherings/${id}/remind`, { method: 'POST', body }),
  notifications: () => request('/notifications'),
  unreadCount: () => request('/notifications/unread-count'),
  readNotification: (nid) => request(`/notifications/${nid}/read`, { method: 'POST' }),
  readAllNotifications: () => request('/notifications/read-all', { method: 'POST' }),
  pushSubscribe: (body) => request('/push/subscribe', { method: 'POST', body }), // {endpoint, keys:{p256dh,auth}}

  // платформа (P2a): каталог, лента, НКО, рейтинг, подписки
  getCities: () => request('/cities'),
  getThemes: () => request('/themes'),
  getBadges: () => request('/badges'),
  getEvents: (qs = '') => request('/events' + qs),
  getEvent: (id) => request(`/events/${id}`),
  eventParticipants: (id, limit = 7) => request(`/events/${id}/participants?limit=${limit}`),
  // Кто ещё идёт на сбор — с userId, чтобы строка вела в профиль. Отдельно от
  // eventParticipants (та публичная и отдаёт только имена): бэк пускает сюда лишь тех,
  // кто сам записан на сбор либо его ведёт, остальным 403.
  eventCoParticipants: (id) => request(`/events/${id}/co-participants`),
  // extra — как у putRsvp: {roleId} для выбора роли. Второй путь записи на сбор, и он
  // обязан принимать ровно то же, что гостевой, иначе «роль исчезает при записи из ленты».
  setEventReg: (id, answer, extra = {}) =>
    request(`/events/${id}/registration`, { method: 'PUT', body: { answer, ...extra } }),
  deleteEventReg: (id) => request(`/events/${id}/registration`, { method: 'DELETE' }),
  myRegistrations: () => request('/me/registrations'),
  // Заявка на роль организатора — путь vol → coord через админа (создание сбора роль
  // больше не повышает). GET отдаёт последнюю заявку или null.
  myRoleRequest: () => request('/me/role-request'),
  createRoleRequest: (body = {}) => request('/me/role-request', { method: 'POST', body }), // {role?, message?}
  myEvents: () => request('/me/events'),   // события, на которые волонтёр записался («Мои мероприятия»)
  uploadImage: (data) => request('/uploads/images', { method: 'POST', body: { data } }),
  getOrgReviews: (id) => request(`/orgs/${id}/reviews`),
  postOrgReview: (id, body) => request(`/orgs/${id}/reviews`, { method: 'POST', body }),
  getEventRegistration: (id) => request(`/events/${id}/registration`),
  confirmParticipation: (id) => request(`/events/${id}/confirm`, { method: 'POST' }),
  getOrgs: () => request('/orgs'),
  getOrgEvents: (id) => request(`/orgs/${id}/events`),
  myOrgApplications: () => request('/me/org-applications'),
  adminOrgApplications: (status = 'pending') => request(`/admin/org-applications?status=${status}`),
  decideOrgApplication: (id, body) => request(`/admin/org-applications/${id}/decision`, { method: 'POST', body }),
  createOrg: (body) => request('/orgs', { method: 'POST', body }), // {name,cat,cityId,aboutRu,aboutKz}
  getOrg: (id) => request(`/orgs/${id}`),
  followOrg: (id) => request(`/orgs/${id}/follow`, { method: 'POST' }),
  unfollowOrg: (id) => request(`/orgs/${id}/follow`, { method: 'DELETE' }),
  myFollows: () => request('/me/follows'),
  leaderboardVolunteers: () => request('/leaderboard/volunteers'),
  userPublic: (id) => request(`/users/${id}`),
  userMe: () => request('/users/me'),
  getConversations: () => request('/conversations'),
  searchUsers: (q) => request('/users/search?q=' + encodeURIComponent(q)),   // поиск для личных сообщений (телефон/имя)
  createConversation: (peerUserId) => request('/conversations', { method: 'POST', body: { peerUserId } }),
  sendConversationMessage: (id, text) => request(`/conversations/${id}/messages`, { method: 'POST', body: { text } }),
  readConversation: (id) => request(`/conversations/${id}/read`, { method: 'POST' }),

  // жалобы (пользовательская модерация)
  submitReport: (body) => request('/reports', { method: 'POST', body }), // {targetType,targetId,reason}

  // модерация (admin)
  adminReports: () => request('/admin/reports'),
  approveOrg: (id, body) => request(`/admin/orgs/${id}/approve`, { method: 'POST', body }),
  rejectOrg: (id, body) => request(`/admin/orgs/${id}/reject`, { method: 'POST', body }),
  reviewReport: (id) => request(`/admin/reports/${id}/review`, { method: 'POST' }),

  // ── организатор / штаб (Manage HQ) ──
  // id идут как есть — стор работает на серверных целочисленных id, снятие мок-префиксов удалено.
  orgEvents: () => request('/me/org/events'),
  myApplications: () => request('/me/org/applications'),
  orgVolunteers: () => request('/me/org/volunteers'),
  createApplication: (eventId, body) => request(`/events/${eventId}/applications`, { method: 'POST', body }),
  actOnApplication: (id, action, body) => request(`/applications/${id}/${action}`, { method: 'POST', body }), // action=accept|decline
  orgAnalytics: () => request('/me/org/analytics'),
  eventApplications: (eventId, status = 'pending') =>
    request(`/events/${eventId}/applications?status=${status}`), // status=pending|accepted|declined|all
  bulkApplications: (ids, action) => request('/applications/bulk', { method: 'POST', body: { ids, action } }), // action=accept|decline
  gatheringCoordinators: (id) => request(`/gatherings/${id}/coordinators`),
  addCoordinator: (id, userId) => request(`/gatherings/${id}/coordinators`, { method: 'POST', body: { userId } }), // только владелец
  removeCoordinator: (id, userId) => request(`/gatherings/${id}/coordinators/${userId}`, { method: 'DELETE' }),   // владельца снять нельзя
  myOrgs: () => request('/me/orgs'),
  patchOrg: (id, patch) => request(`/orgs/${id}`, { method: 'PATCH', body: patch }), // {name?,cat?,cityId?,aboutRu?,aboutKz?}
  orgBroadcast: (body) => request('/me/org/broadcast', { method: 'POST', body }), // {title, textRu, textKz}

  // ── админ-панель (под уже существующие и новые роуты) ──
  // role: all|vol|coord|org|admin — фильтр серверный (список пагинируется по 20,
  // клиентский фильтр видел бы только текущую страницу). Ответ несёт counts по всей выборке.
  adminUsers: (page = 1, search = '', role = 'all') => request(`/admin/users?page=${page}&search=${encodeURIComponent(search)}&role=${encodeURIComponent(role)}`),
  updateUser: (id, patch) => request(`/admin/users/${id}`, { method: 'PATCH', body: patch }),
  adminStats: () => request('/admin/stats'),
  // Очередь заявок на роль организатора. approve выдаёт роль из САМОЙ заявки —
  // тело запроса роль не выбирает (см. backend/routes/admin.py).
  adminRoleRequests: (status = 'pending') => request(`/admin/role-requests?status=${status}`),
  approveRoleRequest: (id, body) => request(`/admin/role-requests/${id}/approve`, { method: 'POST', body }),
  rejectRoleRequest: (id, reason = '', extra = {}) => request(`/admin/role-requests/${id}/reject`, { method: 'POST', body: { reason, ...extra } }),
  adminOrgs: (status = 'all') => request(`/admin/orgs?status=${status}`),
  resolveReport: (id, body) => request(`/admin/reports/${id}/resolve`, { method: 'POST', body }),
  adminEvents: (qs = '') => request('/admin/events' + qs),
  unpublishEvent: (id) => request(`/admin/events/${id}/unpublish`, { method: 'POST' }),
  approveEvent: (id, body) => request(`/admin/events/${id}/approve`, { method: 'POST', body }),   // сбор из очереди модерации → в ленту
  rejectEvent: (id, reason = '', extra = {}) => request(`/admin/events/${id}/reject`, { method: 'POST', body: { reason, ...extra } }), // reason уходит в тело, пустой допустим
  sendBroadcast: (body) => request('/admin/broadcast', { method: 'POST', body }), // {segment, title, textRu, textKz, cityId?}
  adminAnalytics: () => request('/admin/analytics'),

  // ── аккаунт-авторизация (email/пароль) — сосуществует с device-сессией ──
  login: (payload) => request('/auth/login', { method: 'POST', body: payload, auth: false }),        // {identifier, password}
  // Демо-режим презентации (DEMO_MODE=1 на бэке): список личностей и вход за них.
  demoPersonas: () => request('/auth/demo', { auth: false }),
  demoLogin: (persona) => request('/auth/demo', { method: 'POST', body: { persona }, auth: false }),
  register: (payload) => request('/auth/register', { method: 'POST', body: payload }), // данные профиля + версия и подтверждения legal
  refresh: (refreshToken) => request('/auth/refresh', { method: 'POST', bearer: refreshToken }),
  forgotPassword: (email) => request('/auth/forgot-password', { method: 'POST', body: { email }, auth: false }),
};

export { BASE };
