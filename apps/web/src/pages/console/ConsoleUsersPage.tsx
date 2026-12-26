import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  CalendarPlus,
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Copy,
  Download,
  KeyRound,
  Pencil,
  Plus,
  Power,
  Search,
  Upload,
  X,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  CampusItem,
  CoachClassItem,
  CompetitionType,
  ConsoleBatchImportResponse,
  ConsoleUserItem,
  ConsoleUsersResponse,
  TrackSummary,
  UserRole,
} from '@/types/api';
import { useAuthStore } from '@/stores/authStore';
import { PageLoader } from '@/components/ui/PageLoader';

type StatusPill = 'all' | 'expiring_30d' | 'expired' | 'inactive';
type ExpiryMode = 'keep' | '1' | '2' | '3' | 'custom' | 'none';

const ROLE_LABELS: Record<UserRole, string> = {
  super_admin: '超级管理员',
  content_author: '教研作者',
  coach: '教练',
  student: '学生',
};

const ROLE_BADGE_CLASS: Record<UserRole, string> = {
  super_admin:
    'bg-slate-900 text-white dark:bg-blue-600 dark:text-white',
  content_author:
    'bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300',
  coach:
    'bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300',
  student:
    'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300',
};

function computeSeasonExpiryDate(mode: ExpiryMode, customYear: number): string | null {
  const yearNow = new Date().getFullYear();
  if (mode === '1' || mode === '2' || mode === '3') {
    return `${yearNow + Number(mode)}-12-31`;
  }
  if (mode === 'custom') {
    const safeYear = Number.isFinite(customYear) && customYear >= yearNow ? customYear : yearNow + 1;
    return `${safeYear}-12-31`;
  }
  return null;
}

function escapeCsvCell(value: string): string {
  if (/[",\n\r]/.test(value)) {
    return `"${value.replace(/"/g, '""')}"`;
  }
  return value;
}

export const ConsoleUsersPage: React.FC = () => {
  const currentUser = useAuthStore((s) => s.user);
  const currentYear = new Date().getFullYear();

  // Filters & Pagination
  const [searchInput, setSearchInput] = useState('');
  const [queryText, setQueryText] = useState('');
  const [roleFilter, setRoleFilter] = useState<string>('');
  const [campusFilter, setCampusFilter] = useState<string>('');
  const [statusPill, setStatusPill] = useState<StatusPill>('all');
  const [page, setPage] = useState(1);
  const pageSize = 25;

  // Data
  const [usersRes, setUsersRes] = useState<ConsoleUsersResponse | null>(null);
  const [campuses, setCampuses] = useState<CampusItem[]>([]);
  const [tracks, setTracks] = useState<TrackSummary[]>([]);
  const [classes, setClasses] = useState<CoachClassItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busyUserId, setBusyUserId] = useState<string | null>(null);

  // Create / Edit Modal
  const [userModalOpen, setUserModalOpen] = useState(false);
  const [editingUser, setEditingUser] = useState<ConsoleUserItem | null>(null);
  const [formUsername, setFormUsername] = useState('');
  const [formDisplayName, setFormDisplayName] = useState('');
  const [formEmail, setFormEmail] = useState('');
  const [formPassword, setFormPassword] = useState('');
  const [formRole, setFormRole] = useState<UserRole>('student');
  const [formCampusId, setFormCampusId] = useState('');
  const [formCompetitions, setFormCompetitions] = useState<CompetitionType[]>(['oi']);
  const [formTrackCode, setFormTrackCode] = useState('oi_csp_j');
  const [formClassId, setFormClassId] = useState('');
  const [formExpiryMode, setFormExpiryMode] = useState<ExpiryMode>('1');
  const [formCustomYear, setFormCustomYear] = useState(currentYear + 1);
  const [formSubmitting, setFormSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  // Reset Password Result Modal
  const [resetResult, setResetResult] = useState<{
    username: string;
    displayName: string;
    temporaryPassword: string;
  } | null>(null);
  const [copiedPwd, setCopiedPwd] = useState(false);

  // Batch Import Modal
  const [batchModalOpen, setBatchModalOpen] = useState(false);
  const [batchCsv, setBatchCsv] = useState('');
  const [batchCampusId, setBatchCampusId] = useState('');
  const [batchClassId, setBatchClassId] = useState('');
  const [batchCompetitions, setBatchCompetitions] = useState<CompetitionType[]>(['oi']);
  const [batchTrackCode, setBatchTrackCode] = useState('oi_csp_j');
  const [batchExpiryMode, setBatchExpiryMode] = useState<'1' | '2' | '3' | 'custom'>('1');
  const [batchCustomYear, setBatchCustomYear] = useState(currentYear + 1);
  const [batchSubmitting, setBatchSubmitting] = useState(false);
  const [batchError, setBatchError] = useState<string | null>(null);
  const [batchResult, setBatchResult] = useState<ConsoleBatchImportResponse | null>(null);
  const [copiedBatchCsv, setCopiedBatchCsv] = useState(false);

  const trackNameMap = useMemo(() => {
    const map = new Map<string, string>();
    tracks.forEach((t) => map.set(t.code, t.name));
    return map;
  }, [tracks]);

  const loadMeta = useCallback(async () => {
    try {
      const [campRes, trackRes, classRes] = await Promise.allSettled([
        api.getConsoleCampuses(),
        api.getTracks(),
        api.getCoachClasses(),
      ]);
      if (campRes.status === 'fulfilled') setCampuses(campRes.value);
      if (trackRes.status === 'fulfilled') setTracks(trackRes.value);
      if (classRes.status === 'fulfilled') setClasses(classRes.value);
    } catch {
      // auxiliary load failures handled individually
    }
  }, []);

  const loadUsers = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params: Parameters<typeof api.getConsoleUsers>[0] = {
        page,
        page_size: pageSize,
      };
      if (queryText.trim()) params.q = queryText.trim();
      if (roleFilter) params.role = roleFilter;
      if (campusFilter) params.campus_id = campusFilter;
      if (statusPill === 'expiring_30d') params.expiring_within_days = 30;
      else if (statusPill === 'expired') params.expired = true;
      else if (statusPill === 'inactive') params.is_active = false;

      const res = await api.getConsoleUsers(params);
      setUsersRes(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '加载账号列表失败');
    } finally {
      setLoading(false);
    }
  }, [page, queryText, roleFilter, campusFilter, statusPill]);

  useEffect(() => {
    loadMeta();
  }, [loadMeta]);

  useEffect(() => {
    loadUsers();
  }, [loadUsers]);

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setPage(1);
    setQueryText(searchInput);
  };

  const openCreateModal = () => {
    setEditingUser(null);
    setFormUsername('');
    setFormDisplayName('');
    setFormEmail('');
    setFormPassword('');
    setFormRole('student');
    setFormCampusId(campuses[0]?.id || '');
    setFormCompetitions(['oi']);
    setFormTrackCode('oi_csp_j');
    setFormClassId('');
    setFormExpiryMode('1');
    setFormCustomYear(currentYear + 1);
    setFormError(null);
    setUserModalOpen(true);
  };

  const openEditModal = (u: ConsoleUserItem) => {
    setEditingUser(u);
    setFormUsername(u.username);
    setFormDisplayName(u.display_name);
    setFormEmail(u.email || '');
    setFormPassword('');
    setFormRole(u.role);
    setFormCampusId(u.campus_id || '');
    setFormCompetitions(
      u.enabled_competitions && u.enabled_competitions.length > 0
        ? [...u.enabled_competitions]
        : ['oi']
    );
    setFormTrackCode(u.assigned_track_code || 'oi_csp_j');
    setFormClassId('');
    setFormExpiryMode('keep');
    const existingYear = u.expires_at ? Number(u.expires_at.slice(0, 4)) : currentYear + 1;
    setFormCustomYear(Number.isFinite(existingYear) ? existingYear : currentYear + 1);
    setFormError(null);
    setUserModalOpen(true);
  };

  const toggleCompetition = (
    list: CompetitionType[],
    setter: React.Dispatch<React.SetStateAction<CompetitionType[]>>,
    comp: CompetitionType
  ) => {
    if (list.includes(comp)) {
      if (list.length <= 1) return;
      setter(list.filter((c) => c !== comp));
    } else {
      setter([...list, comp]);
    }
  };

  const handleSaveUser = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);

    if (!formDisplayName.trim()) {
      setFormError('请输入姓名');
      return;
    }
    if (!editingUser && (!formUsername.trim() || !formPassword.trim())) {
      setFormError('新建账号必须填写登录账号与初始密码');
      return;
    }

    setFormSubmitting(true);
    try {
      const seasonYears =
        formExpiryMode === '1' || formExpiryMode === '2' || formExpiryMode === '3'
          ? Number(formExpiryMode)
          : undefined;
      const customEndYear = formExpiryMode === 'custom' ? formCustomYear : undefined;

      if (!editingUser) {
        await api.createConsoleUser({
          username: formUsername.trim(),
          password: formPassword,
          display_name: formDisplayName.trim(),
          email: formEmail.trim() || null,
          role: formRole,
          campus_id: formCampusId || null,
          enabled_competitions: formCompetitions,
          assigned_track_code: formTrackCode || null,
          season_years: formExpiryMode === 'none' ? null : seasonYears ?? null,
          custom_end_year: customEndYear ?? null,
          class_id: formRole === 'student' && formClassId ? formClassId : null,
        });
        setNotice(`已创建账号 ${formUsername.trim()}（${formDisplayName.trim()}）`);
      } else {
        const payload: Parameters<typeof api.updateConsoleUser>[1] = {
          display_name: formDisplayName.trim(),
          email: formEmail.trim() || null,
          role: formRole,
          campus_id: formCampusId || null,
          enabled_competitions: formCompetitions,
          assigned_track_code: formTrackCode || null,
        };
        if (formPassword.trim()) {
          payload.new_password = formPassword.trim();
        }
        if (formExpiryMode !== 'keep') {
          if (formExpiryMode === 'none') {
            payload.season_years = null;
            payload.custom_end_year = null;
            payload.expires_at = null;
          } else if (formExpiryMode === 'custom') {
            payload.custom_end_year = formCustomYear;
          } else {
            payload.season_years = Number(formExpiryMode);
          }
        }
        await api.updateConsoleUser(editingUser.id, payload);
        setNotice(`已更新账号 ${editingUser.username}`);
      }

      setUserModalOpen(false);
      await loadUsers();
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : '保存账号失败');
    } finally {
      setFormSubmitting(false);
    }
  };

  const handleRenewUser = async (u: ConsoleUserItem) => {
    setBusyUserId(u.id);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.renewConsoleUser(u.id, { season_years: 1 });
      const newDate = updated.expires_at ? updated.expires_at.slice(0, 10) : '';
      setNotice(`已为 ${u.display_name}（${u.username}）续期 +1 赛年${newDate ? `，到期日 ${newDate}` : ''}`);
      await loadUsers();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '续期失败');
    } finally {
      setBusyUserId(null);
    }
  };

  const handleResetPassword = async (u: ConsoleUserItem) => {
    setBusyUserId(u.id);
    setError(null);
    try {
      const res = await api.resetConsoleUserPassword(u.id);
      setCopiedPwd(false);
      setResetResult({
        username: res.username,
        displayName: u.display_name,
        temporaryPassword: res.temporary_password,
      });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '重置密码失败');
    } finally {
      setBusyUserId(null);
    }
  };

  const handleToggleActive = async (u: ConsoleUserItem) => {
    setBusyUserId(u.id);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.updateConsoleUser(u.id, { is_active: !u.is_active });
      setNotice(
        `账号 ${u.username} 已${updated.is_active ? '启用' : '停用'}`
      );
      await loadUsers();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '切换账号状态失败');
    } finally {
      setBusyUserId(null);
    }
  };

  const handleCopyText = async (text: string, onDone: () => void) => {
    try {
      await navigator.clipboard.writeText(text);
      onDone();
    } catch {
      const ta = document.createElement('textarea');
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
      onDone();
    }
  };

  const openBatchModal = () => {
    setBatchCsv('');
    setBatchCampusId(campuses[0]?.id || '');
    setBatchClassId('');
    setBatchCompetitions(['oi']);
    setBatchTrackCode('oi_csp_j');
    setBatchExpiryMode('1');
    setBatchCustomYear(currentYear + 1);
    setBatchError(null);
    setBatchResult(null);
    setCopiedBatchCsv(false);
    setBatchModalOpen(true);
  };

  const handleBatchImport = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!batchCsv.trim()) {
      setBatchError('请粘贴学生名单 CSV 内容');
      return;
    }
    setBatchSubmitting(true);
    setBatchError(null);
    try {
      const res = await api.batchImportConsoleUsers({
        csv_text: batchCsv,
        campus_id: batchCampusId || null,
        class_id: batchClassId || null,
        enabled_competitions: batchCompetitions,
        assigned_track_code: batchTrackCode || null,
        season_years: batchExpiryMode === 'custom' ? null : Number(batchExpiryMode),
        custom_end_year: batchExpiryMode === 'custom' ? batchCustomYear : null,
      });
      setBatchResult(res);
      await loadUsers();
    } catch (err) {
      setBatchError(err instanceof ApiError ? err.message : '批量导入失败');
    } finally {
      setBatchSubmitting(false);
    }
  };

  const buildBatchResultCsv = (res: ConsoleBatchImportResponse): string => {
    const header = 'username,display_name,initial_password,expires_at,assigned_track_code';
    const rows = res.created.map((item) =>
      [
        item.username,
        item.display_name,
        item.initial_password,
        item.expires_at ? item.expires_at.slice(0, 10) : '',
        item.assigned_track_code || '',
      ]
        .map(escapeCsvCell)
        .join(',')
    );
    return [header, ...rows].join('\n');
  };

  const handleDownloadBatchCsv = () => {
    if (!batchResult) return;
    const csv = '\uFEFF' + buildBatchResultCsv(batchResult);
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    const today = new Date().toISOString().slice(0, 10);
    a.download = `student-initial-passwords-${today}.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1500);
  };

  const items = usersRes?.items || [];
  const total = usersRes?.total || 0;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const summary = usersRes?.summary;

  const computedFormExpiry = computeSeasonExpiryDate(formExpiryMode, formCustomYear);
  const computedBatchExpiry = computeSeasonExpiryDate(batchExpiryMode, batchCustomYear);

  return (
    <div className="max-w-[1360px] w-full mx-auto px-6 py-6 space-y-5">
      {/* Header + Primary Actions */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-4">
          <h1 className="text-xl font-bold tracking-tight text-slate-900 dark:text-white">
            账号管理
          </h1>
          {summary && (
            <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500 dark:text-slate-400 tabular-nums">
              <span>共 {summary.total_users} 账号</span>
              <span>·</span>
              <span>活跃学生 {summary.active_students}</span>
              <span>·</span>
              <span>教师 {summary.teachers}</span>
              {summary.expiring_30d > 0 && (
                <>
                  <span>·</span>
                  <span className="text-amber-600 dark:text-amber-400 font-medium">
                    临期 {summary.expiring_30d}
                  </span>
                </>
              )}
              {summary.expired_count > 0 && (
                <>
                  <span>·</span>
                  <span className="text-red-600 dark:text-red-400 font-medium">
                    已到期 {summary.expired_count}
                  </span>
                </>
              )}
            </div>
          )}
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={openBatchModal}
            className="h-9 px-3.5 rounded-lg border border-blue-200 dark:border-blue-800 bg-blue-50/70 dark:bg-blue-950/40 hover:bg-blue-100/80 dark:hover:bg-blue-950/70 text-blue-700 dark:text-blue-300 text-xs font-semibold inline-flex items-center gap-1.5 transition-colors"
          >
            <Upload className="w-3.5 h-3.5" />
            批量导入学生
          </button>
          <button
            type="button"
            onClick={openCreateModal}
            className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5 shadow-sm transition-colors"
          >
            <Plus className="w-3.5 h-3.5" />
            新建账号
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 dark:border-red-900/60 bg-red-50 dark:bg-red-950/30 px-4 py-3 text-xs text-red-700 dark:text-red-300 flex items-center justify-between gap-3">
          <span className="inline-flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            {error}
          </span>
          <button type="button" onClick={() => setError(null)} className="font-semibold hover:underline">
            关闭
          </button>
        </div>
      )}

      {notice && (
        <div className="rounded-xl border border-emerald-200 dark:border-emerald-900/60 bg-emerald-50 dark:bg-emerald-950/30 px-4 py-3 text-xs text-emerald-700 dark:text-emerald-300 flex items-center justify-between gap-3">
          <span className="inline-flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            {notice}
          </span>
          <button type="button" onClick={() => setNotice(null)} className="font-semibold hover:underline">
            关闭
          </button>
        </div>
      )}

      {/* Compact Filter Bar */}
      <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card space-y-3">
        <div className="flex flex-wrap items-center gap-2.5 text-xs">
          <form onSubmit={handleSearchSubmit} className="relative flex-1 min-w-[220px] max-w-sm">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder="搜索账号或姓名..."
              className="w-full h-9 pl-8 pr-16 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-slate-100 focus:outline-none focus:border-blue-500"
            />
            <button
              type="submit"
              className="absolute right-1.5 top-1/2 -translate-y-1/2 h-6 px-2.5 rounded-md bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 dark:hover:bg-slate-700 text-[11px] font-medium text-slate-700 dark:text-slate-200"
            >
              搜索
            </button>
          </form>

          <select
            value={roleFilter}
            onChange={(e) => {
              setRoleFilter(e.target.value);
              setPage(1);
            }}
            className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-700 dark:text-slate-200"
          >
            <option value="">全部角色</option>
            <option value="student">学生 (student)</option>
            <option value="coach">教练 (coach)</option>
            <option value="content_author">教研作者 (content_author)</option>
            <option value="super_admin">超级管理员 (super_admin)</option>
          </select>

          <select
            value={campusFilter}
            onChange={(e) => {
              setCampusFilter(e.target.value);
              setPage(1);
            }}
            className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-700 dark:text-slate-200"
          >
            <option value="">全部校区</option>
            {campuses.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>

          <div className="inline-flex p-1 rounded-lg bg-slate-100 dark:bg-slate-800 font-medium">
            {(
              [
                { key: 'all', label: '全部' },
                { key: 'expiring_30d', label: '30天临期' },
                { key: 'expired', label: '已到期' },
                { key: 'inactive', label: '已停用' },
              ] as Array<{ key: StatusPill; label: string }>
            ).map((pill) => (
              <button
                key={pill.key}
                type="button"
                onClick={() => {
                  setStatusPill(pill.key);
                  setPage(1);
                }}
                className={`px-3 py-1 rounded-md transition-all ${
                  statusPill === pill.key
                    ? 'bg-white dark:bg-slate-900 text-blue-600 dark:text-blue-400 shadow-sm'
                    : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
                }`}
              >
                {pill.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Paginated User Table */}
      <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
        {loading && !usersRes ? (
          <PageLoader compact />
        ) : items.length === 0 ? (
          <div className="py-12 text-center text-xs text-slate-400">暂无符合条件的账号</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-100 dark:border-slate-800 text-slate-500 dark:text-slate-400 bg-slate-50/60 dark:bg-slate-950/40">
                  <th className="py-3 px-4 font-medium">账号 / 姓名</th>
                  <th className="py-3 px-3 font-medium">角色</th>
                  <th className="py-3 px-3 font-medium">校区</th>
                  <th className="py-3 px-3 font-medium">开通科目</th>
                  <th className="py-3 px-3 font-medium">目标赛段</th>
                  <th className="py-3 px-3 font-medium">赛年到期日</th>
                  <th className="py-3 px-3 font-medium">状态</th>
                  <th className="py-3 px-4 font-medium text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {items.map((u) => {
                  const comps = u.enabled_competitions || [];
                  const days = u.days_until_expiry;
                  const isExpired = Boolean(u.is_expired) || (days !== null && days <= 0);
                  const isExpiringSoon = !isExpired && days !== null && days <= 30;
                  const isSelf = currentUser?.id === u.id;
                  const busy = busyUserId === u.id;

                  return (
                    <tr
                      key={u.id}
                      className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40 transition-colors"
                    >
                      <td className="py-3 px-4">
                        <div className="font-semibold text-slate-900 dark:text-white flex items-center gap-1.5">
                          <span>{u.display_name}</span>
                          {isSelf && (
                            <span className="px-1.5 py-0.5 rounded bg-blue-50 dark:bg-blue-950/60 text-blue-600 dark:text-blue-400 text-[10px]">
                              当前
                            </span>
                          )}
                        </div>
                        <div className="font-mono text-[11px] text-slate-400">
                          {u.username}
                        </div>
                      </td>
                      <td className="py-3 px-3 whitespace-nowrap">
                        <span
                          className={`inline-flex px-2 py-0.5 rounded-md text-[11px] font-semibold ${ROLE_BADGE_CLASS[u.role]}`}
                        >
                          {ROLE_LABELS[u.role]}
                        </span>
                      </td>
                      <td className="py-3 px-3 text-slate-600 dark:text-slate-300 whitespace-nowrap">
                        {u.campus_name || '—'}
                      </td>
                      <td className="py-3 px-3 whitespace-nowrap">
                        <div className="flex items-center gap-1">
                          {comps.length === 0 ? (
                            <span className="text-slate-400">—</span>
                          ) : (
                            comps.map((c) => (
                              <span
                                key={c}
                                className={`px-1.5 py-0.5 rounded font-mono text-[11px] font-semibold uppercase ${
                                  c === 'oi'
                                    ? 'bg-blue-50 dark:bg-blue-950/50 text-blue-700 dark:text-blue-300'
                                    : 'bg-purple-50 dark:bg-purple-950/50 text-purple-700 dark:text-purple-300'
                                }`}
                              >
                                {c}
                              </span>
                            ))
                          )}
                        </div>
                      </td>
                      <td className="py-3 px-3 text-slate-600 dark:text-slate-300 whitespace-nowrap">
                        {u.assigned_track_code
                          ? trackNameMap.get(u.assigned_track_code) || u.assigned_track_code
                          : '—'}
                      </td>
                      <td className="py-3 px-3 whitespace-nowrap">
                        {!u.expires_at ? (
                          <span className="text-slate-400">长期</span>
                        ) : (
                          <div className="flex items-center gap-1.5 tabular-nums">
                            <span className="font-mono text-slate-700 dark:text-slate-200">
                              {u.expires_at.slice(0, 10)}
                            </span>
                            <span
                              className={`px-1.5 py-0.5 rounded text-[10px] font-semibold ${
                                isExpired
                                  ? 'bg-red-50 dark:bg-red-950/50 text-red-700 dark:text-red-300'
                                  : isExpiringSoon
                                  ? 'bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-300'
                                  : 'bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300'
                              }`}
                            >
                              {isExpired
                                ? '已到期'
                                : days !== null
                                ? `${days}天`
                                : '有效'}
                            </span>
                          </div>
                        )}
                      </td>
                      <td className="py-3 px-3 whitespace-nowrap">
                        <span
                          className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium ${
                            u.is_active
                              ? 'bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300'
                              : 'bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400'
                          }`}
                        >
                          <span
                            className={`w-1.5 h-1.5 rounded-full ${
                              u.is_active ? 'bg-emerald-500' : 'bg-slate-400'
                            }`}
                          />
                          {u.is_active ? '启用' : '停用'}
                        </span>
                      </td>
                      <td className="py-3 px-4 text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1">
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => openEditModal(u)}
                            className="h-7 px-2 rounded-md border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200 inline-flex items-center gap-1"
                          >
                            <Pencil className="w-3 h-3" />
                            编辑
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleRenewUser(u)}
                            className="h-7 px-2 rounded-md border border-blue-200 dark:border-blue-800 bg-blue-50/70 dark:bg-blue-950/40 hover:bg-blue-100 dark:hover:bg-blue-950/70 text-blue-700 dark:text-blue-300 font-medium inline-flex items-center gap-1 disabled:opacity-50"
                          >
                            <CalendarPlus className="w-3 h-3" />
                            +1赛年
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleResetPassword(u)}
                            className="h-7 px-2 rounded-md border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200 inline-flex items-center gap-1 disabled:opacity-50"
                          >
                            <KeyRound className="w-3 h-3" />
                            重置密码
                          </button>
                          <button
                            type="button"
                            disabled={busy || isSelf}
                            onClick={() => handleToggleActive(u)}
                            className={`h-7 px-2 rounded-md border inline-flex items-center gap-1 disabled:opacity-40 ${
                              u.is_active
                                ? 'border-slate-200 dark:border-slate-700 hover:border-red-300 hover:text-red-600 text-slate-600 dark:text-slate-300'
                                : 'border-emerald-200 dark:border-emerald-800 text-emerald-700 dark:text-emerald-300 hover:bg-emerald-50 dark:hover:bg-emerald-950/30'
                            }`}
                          >
                            <Power className="w-3 h-3" />
                            {u.is_active ? '停用' : '启用'}
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination */}
        <div className="px-4 py-3 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
          <span className="tabular-nums">
            共 {total} 条 · 第 {page} / {totalPages} 页
          </span>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={page <= 1 || loading}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="h-7 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-40 inline-flex items-center gap-1"
            >
              <ChevronLeft className="w-3.5 h-3.5" />
              上一页
            </button>
            <button
              type="button"
              disabled={page >= totalPages || loading}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              className="h-7 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-40 inline-flex items-center gap-1"
            >
              下一页
              <ChevronRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </div>

      {/* Create / Edit Account Modal */}
      {userModalOpen && (
        <div className="fixed inset-0 z-50 bg-slate-950/45 backdrop-blur-[1px] flex items-center justify-center p-4">
          <div className="w-full max-w-xl rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-elevated overflow-hidden">
            <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
              <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                {editingUser ? `编辑账号 · ${editingUser.username}` : '新建账号'}
              </h2>
              <button
                type="button"
                onClick={() => setUserModalOpen(false)}
                className="w-7 h-7 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 flex items-center justify-center text-slate-400"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleSaveUser} className="p-5 space-y-4 text-xs max-h-[82vh] overflow-y-auto">
              {formError && (
                <div className="rounded-lg border border-red-200 dark:border-red-900 bg-red-50 dark:bg-red-950/40 px-3 py-2 text-red-700 dark:text-red-300">
                  {formError}
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
                <div>
                  <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1">
                    登录账号 *
                  </label>
                  <input
                    required
                    disabled={Boolean(editingUser)}
                    value={formUsername}
                    onChange={(e) => setFormUsername(e.target.value)}
                    placeholder="如 stu_2027_01"
                    className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 disabled:bg-slate-100 dark:disabled:bg-slate-800 font-mono"
                  />
                </div>
                <div>
                  <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1">
                    姓名 *
                  </label>
                  <input
                    required
                    value={formDisplayName}
                    onChange={(e) => setFormDisplayName(e.target.value)}
                    placeholder="真实姓名或显示名"
                    className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                  />
                </div>
                <div>
                  <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1">
                    {editingUser ? '重置密码（可选）' : '初始密码 *'}
                  </label>
                  <input
                    type="password"
                    required={!editingUser}
                    value={formPassword}
                    onChange={(e) => setFormPassword(e.target.value)}
                    placeholder={editingUser ? '留空则保持原密码' : '至少 6 位密码'}
                    className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono"
                  />
                </div>
                <div>
                  <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1">
                    邮箱（可选）
                  </label>
                  <input
                    type="email"
                    value={formEmail}
                    onChange={(e) => setFormEmail(e.target.value)}
                    placeholder="name@school.edu"
                    className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                  />
                </div>
                <div>
                  <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1">
                    角色
                  </label>
                  <select
                    value={formRole}
                    onChange={(e) => {
                      const nextRole = e.target.value as UserRole;
                      setFormRole(nextRole);
                      if (!editingUser) {
                        setFormExpiryMode(nextRole === 'student' ? '1' : 'none');
                      }
                    }}
                    className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                  >
                    <option value="student">学生 (student)</option>
                    <option value="coach">教练 (coach)</option>
                    <option value="content_author">教研作者 (content_author)</option>
                    <option value="super_admin">超级管理员 (super_admin)</option>
                  </select>
                </div>
                <div>
                  <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1">
                    所属校区
                  </label>
                  <select
                    value={formCampusId}
                    onChange={(e) => setFormCampusId(e.target.value)}
                    className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                  >
                    <option value="">未分配校区</option>
                    {campuses.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1">
                    目标赛段
                  </label>
                  <select
                    value={formTrackCode}
                    onChange={(e) => setFormTrackCode(e.target.value)}
                    className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                  >
                    <option value="">未指定</option>
                    {!tracks.some((t) => t.code === 'oi_cpp_0') && (
                      <option value="oi_cpp_0">Phase 0 · 零基础启蒙 (oi_cpp_0)</option>
                    )}
                    {tracks.map((t) => (
                      <option key={t.code} value={t.code}>
                        {t.name} ({t.code})
                      </option>
                    ))}
                  </select>
                </div>

                {!editingUser && formRole === 'student' && (
                  <div>
                    <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1">
                      加入班级（可选）
                    </label>
                    <select
                      value={formClassId}
                      onChange={(e) => setFormClassId(e.target.value)}
                      className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                    >
                      <option value="">暂不入班</option>
                      {classes.map((cls) => (
                        <option key={cls.id} value={cls.id}>
                          {cls.name}
                        </option>
                      ))}
                    </select>
                  </div>
                )}
              </div>

              {/* Enabled Competitions */}
              <div>
                <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1.5">
                  开通科目授权
                </label>
                <div className="flex items-center gap-3">
                  {(['oi', 'llm'] as CompetitionType[]).map((comp) => {
                    const checked = formCompetitions.includes(comp);
                    return (
                      <label
                        key={comp}
                        className={`h-9 px-3.5 rounded-lg border cursor-pointer inline-flex items-center gap-2 font-semibold transition-colors ${
                          checked
                            ? 'border-blue-500 bg-blue-50/70 dark:bg-blue-950/50 text-blue-700 dark:text-blue-300'
                            : 'border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-400'
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() =>
                            toggleCompetition(formCompetitions, setFormCompetitions, comp)
                          }
                          className="rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                        />
                        {comp === 'oi' ? 'OI 信息学竞赛' : 'LLM 人工智能竞赛'}
                      </label>
                    );
                  })}
                </div>
              </div>

              {/* Season-Year (12.31) Expiry Selector */}
              <div className="rounded-xl border border-slate-200/90 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/60 p-3.5 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-semibold text-slate-800 dark:text-slate-100">
                    赛年制有效期（12.31 截止）
                  </span>
                  <span className="px-2.5 py-0.5 rounded-md bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 font-mono font-semibold text-blue-600 dark:text-blue-400 tabular-nums">
                    {formExpiryMode === 'keep'
                      ? `当前：${editingUser?.expires_at ? editingUser.expires_at.slice(0, 10) : '长期'}`
                      : formExpiryMode === 'none'
                      ? '到期日：长期有效'
                      : `到期日：${computedFormExpiry}`}
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {editingUser && (
                    <button
                      type="button"
                      onClick={() => setFormExpiryMode('keep')}
                      className={`h-8 px-3 rounded-lg border font-medium transition-colors ${
                        formExpiryMode === 'keep'
                          ? 'border-blue-600 bg-blue-600 text-white'
                          : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300'
                      }`}
                    >
                      保持当前
                    </button>
                  )}
                  {(['1', '2', '3'] as const).map((yr) => (
                    <button
                      key={yr}
                      type="button"
                      onClick={() => setFormExpiryMode(yr)}
                      className={`h-8 px-3 rounded-lg border font-medium transition-colors tabular-nums ${
                        formExpiryMode === yr
                          ? 'border-blue-600 bg-blue-600 text-white'
                          : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300'
                      }`}
                    >
                      {yr}赛年 ({currentYear + Number(yr)}-12-31)
                    </button>
                  ))}
                  <button
                    type="button"
                    onClick={() => setFormExpiryMode('custom')}
                    className={`h-8 px-3 rounded-lg border font-medium transition-colors ${
                      formExpiryMode === 'custom'
                        ? 'border-blue-600 bg-blue-600 text-white'
                        : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300'
                    }`}
                  >
                    自定义年份
                  </button>
                  {formRole !== 'student' && (
                    <button
                      type="button"
                      onClick={() => setFormExpiryMode('none')}
                      className={`h-8 px-3 rounded-lg border font-medium transition-colors ${
                        formExpiryMode === 'none'
                          ? 'border-blue-600 bg-blue-600 text-white'
                          : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300'
                      }`}
                    >
                      长期有效
                    </button>
                  )}
                </div>

                {formExpiryMode === 'custom' && (
                  <div className="flex items-center gap-2 pt-1">
                    <label className="text-slate-500 dark:text-slate-400">截止年份</label>
                    <input
                      type="number"
                      min={currentYear}
                      max={currentYear + 10}
                      value={formCustomYear}
                      onChange={(e) => setFormCustomYear(Number(e.target.value))}
                      className="w-24 h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 font-mono tabular-nums"
                    />
                    <span className="font-mono text-slate-500 dark:text-slate-400">
                      -12-31
                    </span>
                  </div>
                )}
              </div>

              <div className="flex items-center justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setUserModalOpen(false)}
                  className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 font-medium"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={formSubmitting}
                  className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white font-semibold"
                >
                  {formSubmitting ? '保存中...' : editingUser ? '保存修改' : '确认创建'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Temporary Password Result Modal */}
      {resetResult && (
        <div className="fixed inset-0 z-50 bg-slate-950/45 backdrop-blur-[1px] flex items-center justify-center p-4">
          <div className="w-full max-w-md rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-elevated p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
                <KeyRound className="w-4 h-4 text-blue-600 dark:text-blue-400" />
                临时密码已生成
              </h2>
              <button
                type="button"
                onClick={() => setResetResult(null)}
                className="w-7 h-7 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 flex items-center justify-center text-slate-400"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="text-xs text-slate-600 dark:text-slate-300">
              账号：<span className="font-mono font-semibold text-slate-900 dark:text-white">{resetResult.username}</span>（{resetResult.displayName}）
            </div>

            <div className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 p-3.5 flex items-center justify-between gap-3">
              <span className="font-mono text-base font-bold tracking-wide text-slate-900 dark:text-white select-all">
                {resetResult.temporaryPassword}
              </span>
              <button
                type="button"
                onClick={() =>
                  handleCopyText(resetResult.temporaryPassword, () => setCopiedPwd(true))
                }
                className="h-8 px-3 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5 shrink-0"
              >
                {copiedPwd ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
                {copiedPwd ? '已复制' : '复制密码'}
              </button>
            </div>

            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => setResetResult(null)}
                className="h-8 px-4 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800"
              >
                完成
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Batch Import Students Modal */}
      {batchModalOpen && (
        <div className="fixed inset-0 z-50 bg-slate-950/45 backdrop-blur-[1px] flex items-center justify-center p-4">
          <div className="w-full max-w-2xl rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-elevated overflow-hidden">
            <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
              <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                批量导入学生账号
              </h2>
              <button
                type="button"
                onClick={() => setBatchModalOpen(false)}
                className="w-7 h-7 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 flex items-center justify-center text-slate-400"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 space-y-4 text-xs max-h-[82vh] overflow-y-auto">
              {batchError && (
                <div className="rounded-lg border border-red-200 dark:border-red-900 bg-red-50 dark:bg-red-950/40 px-3 py-2 text-red-700 dark:text-red-300">
                  {batchError}
                </div>
              )}

              {!batchResult ? (
                <form onSubmit={handleBatchImport} className="space-y-4">
                  <div>
                    <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1">
                      CSV 名单（密码留空将自动生成安全初始密码）
                    </label>
                    <textarea
                      required
                      rows={6}
                      value={batchCsv}
                      onChange={(e) => setBatchCsv(e.target.value)}
                      placeholder={'username,display_name,password\nstu01,王小明,\nstu02,李小红,Pass1234!'}
                      className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 p-3 font-mono text-xs leading-relaxed focus:outline-none focus:border-blue-500"
                    />
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                    <div>
                      <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1">
                        所属校区
                      </label>
                      <select
                        value={batchCampusId}
                        onChange={(e) => setBatchCampusId(e.target.value)}
                        className="w-full h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                      >
                        <option value="">默认 / 未分配</option>
                        {campuses.map((c) => (
                          <option key={c.id} value={c.id}>
                            {c.name}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1">
                        自动入班（可选）
                      </label>
                      <select
                        value={batchClassId}
                        onChange={(e) => setBatchClassId(e.target.value)}
                        className="w-full h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                      >
                        <option value="">暂不入班</option>
                        {classes.map((cls) => (
                          <option key={cls.id} value={cls.id}>
                            {cls.name}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1">
                        目标赛段
                      </label>
                      <select
                        value={batchTrackCode}
                        onChange={(e) => setBatchTrackCode(e.target.value)}
                        className="w-full h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                      >
                        {!tracks.some((t) => t.code === 'oi_cpp_0') && (
                          <option value="oi_cpp_0">Phase 0 · 零基础启蒙</option>
                        )}
                        {tracks.map((t) => (
                          <option key={t.code} value={t.code}>
                            {t.name}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex items-center gap-2.5">
                      <span className="font-medium text-slate-600 dark:text-slate-300">
                        开通科目：
                      </span>
                      {(['oi', 'llm'] as CompetitionType[]).map((comp) => {
                        const checked = batchCompetitions.includes(comp);
                        return (
                          <label
                            key={comp}
                            className={`h-8 px-3 rounded-lg border cursor-pointer inline-flex items-center gap-1.5 font-semibold ${
                              checked
                                ? 'border-blue-500 bg-blue-50/70 dark:bg-blue-950/50 text-blue-700 dark:text-blue-300'
                                : 'border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-400'
                            }`}
                          >
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={() =>
                                toggleCompetition(batchCompetitions, setBatchCompetitions, comp)
                              }
                              className="rounded border-slate-300 text-blue-600"
                            />
                            {comp.toUpperCase()}
                          </label>
                        );
                      })}
                    </div>
                  </div>

                  {/* Season Years Selector */}
                  <div className="rounded-xl border border-slate-200/90 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/60 p-3.5 space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-semibold text-slate-800 dark:text-slate-100">
                        统一赛年有效期
                      </span>
                      <span className="px-2.5 py-0.5 rounded-md bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 font-mono font-semibold text-blue-600 dark:text-blue-400 tabular-nums">
                        到期日：{computedBatchExpiry}
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {(['1', '2', '3'] as const).map((yr) => (
                        <button
                          key={yr}
                          type="button"
                          onClick={() => setBatchExpiryMode(yr)}
                          className={`h-8 px-3 rounded-lg border font-medium tabular-nums ${
                            batchExpiryMode === yr
                              ? 'border-blue-600 bg-blue-600 text-white'
                              : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300'
                          }`}
                        >
                          {yr}赛年 ({currentYear + Number(yr)}-12-31)
                        </button>
                      ))}
                      <button
                        type="button"
                        onClick={() => setBatchExpiryMode('custom')}
                        className={`h-8 px-3 rounded-lg border font-medium ${
                          batchExpiryMode === 'custom'
                            ? 'border-blue-600 bg-blue-600 text-white'
                            : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300'
                        }`}
                      >
                        自定义年份
                      </button>
                      {batchExpiryMode === 'custom' && (
                        <input
                          type="number"
                          min={currentYear}
                          max={currentYear + 10}
                          value={batchCustomYear}
                          onChange={(e) => setBatchCustomYear(Number(e.target.value))}
                          className="w-24 h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 font-mono tabular-nums"
                        />
                      )}
                    </div>
                  </div>

                  <div className="flex items-center justify-end gap-2 pt-1">
                    <button
                      type="button"
                      onClick={() => setBatchModalOpen(false)}
                      className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 font-medium"
                    >
                      取消
                    </button>
                    <button
                      type="submit"
                      disabled={batchSubmitting}
                      className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white font-semibold"
                    >
                      {batchSubmitting ? '导入中...' : '开始批量导入'}
                    </button>
                  </div>
                </form>
              ) : (
                <div className="space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-200 dark:border-emerald-900/60 bg-emerald-50/70 dark:bg-emerald-950/30 p-3.5">
                    <div className="flex items-center gap-3 font-semibold tabular-nums">
                      <span className="text-emerald-700 dark:text-emerald-300 inline-flex items-center gap-1.5">
                        <CheckCircle2 className="w-4 h-4" />
                        成功创建 {batchResult.created_count} 个账号
                      </span>
                      {batchResult.skipped_count > 0 && (
                        <span className="text-amber-700 dark:text-amber-300">
                          跳过 {batchResult.skipped_count} 行
                        </span>
                      )}
                    </div>
                    {batchResult.created.length > 0 && (
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() =>
                            handleCopyText(buildBatchResultCsv(batchResult), () =>
                              setCopiedBatchCsv(true)
                            )
                          }
                          className="h-8 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200 font-semibold inline-flex items-center gap-1.5"
                        >
                          {copiedBatchCsv ? (
                            <Check className="w-3.5 h-3.5 text-emerald-600" />
                          ) : (
                            <Copy className="w-3.5 h-3.5" />
                          )}
                          {copiedBatchCsv ? '已复制 CSV' : '复制 CSV'}
                        </button>
                        <button
                          type="button"
                          onClick={handleDownloadBatchCsv}
                          className="h-8 px-3 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-semibold inline-flex items-center gap-1.5"
                        >
                          <Download className="w-3.5 h-3.5" />
                          下载初始密码表 (.csv)
                        </button>
                      </div>
                    )}
                  </div>

                  {batchResult.created.length > 0 && (
                    <div className="rounded-xl border border-slate-200 dark:border-slate-800 overflow-hidden">
                      <div className="overflow-x-auto max-h-60">
                        <table className="w-full text-left text-xs">
                          <thead>
                            <tr className="border-b border-slate-100 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 text-slate-500">
                              <th className="py-2 px-3 font-medium">账号</th>
                              <th className="py-2 px-3 font-medium">姓名</th>
                              <th className="py-2 px-3 font-medium">初始密码</th>
                              <th className="py-2 px-3 font-medium">赛年到期日</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                            {batchResult.created.map((row) => (
                              <tr key={row.id}>
                                <td className="py-2 px-3 font-mono font-medium">{row.username}</td>
                                <td className="py-2 px-3">{row.display_name}</td>
                                <td className="py-2 px-3 font-mono font-semibold text-blue-700 dark:text-blue-300 select-all">
                                  {row.initial_password}
                                </td>
                                <td className="py-2 px-3 font-mono tabular-nums text-slate-500">
                                  {row.expires_at ? row.expires_at.slice(0, 10) : '—'}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}

                  {batchResult.skipped.length > 0 && (
                    <div className="rounded-xl border border-amber-200 dark:border-amber-900/60 bg-amber-50/50 dark:bg-amber-950/20 p-3 space-y-1.5">
                      <div className="font-semibold text-amber-800 dark:text-amber-300">
                        跳过行明细
                      </div>
                      <div className="space-y-1 max-h-36 overflow-y-auto">
                        {batchResult.skipped.map((s, idx) => (
                          <div
                            key={`${s.line}-${idx}`}
                            className="flex items-center justify-between gap-2 text-[11px] text-amber-700 dark:text-amber-300"
                          >
                            <span className="font-mono">
                              第 {s.line} 行 · {s.username || '(空)'}
                            </span>
                            <span>{s.reason}</span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  <div className="flex justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => {
                        setBatchResult(null);
                        setBatchCsv('');
                      }}
                      className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 font-medium"
                    >
                      继续导入
                    </button>
                    <button
                      type="button"
                      onClick={() => setBatchModalOpen(false)}
                      className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-semibold"
                    >
                      完成
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default ConsoleUsersPage;
