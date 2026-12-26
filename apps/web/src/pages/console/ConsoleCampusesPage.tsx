import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  Building2,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  GraduationCap,
  MapPin,
  Pencil,
  Plus,
  Power,
  Search,
  Users,
  X,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  CampusItem,
  CompetitionType,
  ConsoleUserItem,
  ConsoleUsersResponse,
  TrackSummary,
} from '@/types/api';
import { PageLoader } from '@/components/ui/PageLoader';

export const ConsoleCampusesPage: React.FC = () => {
  const [campuses, setCampuses] = useState<CampusItem[]>([]);
  const [tracks, setTracks] = useState<TrackSummary[]>([]);
  const [campusesLoading, setCampusesLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Campus Create / Edit Modal
  const [campusModalOpen, setCampusModalOpen] = useState(false);
  const [editingCampus, setEditingCampus] = useState<CampusItem | null>(null);
  const [campusName, setCampusName] = useState('');
  const [campusCode, setCampusCode] = useState('');
  const [campusAddress, setCampusAddress] = useState('');
  const [campusActive, setCampusActive] = useState(true);
  const [campusSaving, setCampusSaving] = useState(false);
  const [campusFormError, setCampusFormError] = useState<string | null>(null);
  const [togglingCampusId, setTogglingCampusId] = useState<string | null>(null);

  // Student Subject Auth & Track Assignment
  const [searchInput, setSearchInput] = useState('');
  const [queryText, setQueryText] = useState('');
  const [campusFilter, setCampusFilter] = useState('');
  const [page, setPage] = useState(1);
  const pageSize = 20;
  const [studentsRes, setStudentsRes] = useState<ConsoleUsersResponse | null>(null);
  const [studentsLoading, setStudentsLoading] = useState(true);
  const [rowStatus, setRowStatus] = useState<
    Record<string, { state: 'saving' | 'saved' | 'error'; message?: string }>
  >({});

  const loadCampuses = useCallback(async () => {
    setCampusesLoading(true);
    try {
      const [cList, tList] = await Promise.all([api.getConsoleCampuses(), api.getTracks()]);
      setCampuses(cList);
      setTracks(tList);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '加载校区信息失败');
    } finally {
      setCampusesLoading(false);
    }
  }, []);

  const loadStudents = useCallback(async () => {
    setStudentsLoading(true);
    try {
      const res = await api.getConsoleUsers({
        role: 'student',
        q: queryText.trim() || undefined,
        campus_id: campusFilter || undefined,
        page,
        page_size: pageSize,
      });
      setStudentsRes(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '加载学生授权列表失败');
    } finally {
      setStudentsLoading(false);
    }
  }, [queryText, campusFilter, page]);

  useEffect(() => {
    loadCampuses();
  }, [loadCampuses]);

  useEffect(() => {
    loadStudents();
  }, [loadStudents]);

  const openCreateCampus = () => {
    setEditingCampus(null);
    setCampusName('');
    setCampusCode('');
    setCampusAddress('');
    setCampusActive(true);
    setCampusFormError(null);
    setCampusModalOpen(true);
  };

  const openEditCampus = (c: CampusItem) => {
    setEditingCampus(c);
    setCampusName(c.name);
    setCampusCode(c.code);
    setCampusAddress(c.address || '');
    setCampusActive(c.is_active);
    setCampusFormError(null);
    setCampusModalOpen(true);
  };

  const handleSaveCampus = async (e: React.FormEvent) => {
    e.preventDefault();
    setCampusFormError(null);
    if (!campusName.trim()) {
      setCampusFormError('请输入校区名称');
      return;
    }
    if (!editingCampus && !campusCode.trim()) {
      setCampusFormError('请输入校区编码');
      return;
    }

    setCampusSaving(true);
    try {
      if (!editingCampus) {
        await api.createConsoleCampus({
          name: campusName.trim(),
          code: campusCode.trim(),
          address: campusAddress.trim() || null,
          is_active: campusActive,
        });
        setNotice(`已新建校区「${campusName.trim()}」`);
      } else {
        await api.updateConsoleCampus(editingCampus.id, {
          name: campusName.trim(),
          address: campusAddress.trim() || null,
          is_active: campusActive,
        });
        setNotice(`已更新校区「${campusName.trim()}」`);
      }
      setCampusModalOpen(false);
      await loadCampuses();
    } catch (err) {
      setCampusFormError(err instanceof ApiError ? err.message : '保存校区失败');
    } finally {
      setCampusSaving(false);
    }
  };

  const handleToggleCampusActive = async (c: CampusItem) => {
    setTogglingCampusId(c.id);
    setError(null);
    try {
      const updated = await api.updateConsoleCampus(c.id, { is_active: !c.is_active });
      setCampuses((prev) => prev.map((item) => (item.id === c.id ? updated : item)));
      setNotice(`校区「${c.name}」已${updated.is_active ? '启用' : '停用'}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '切换校区状态失败');
    } finally {
      setTogglingCampusId(null);
    }
  };

  const patchStudentInline = async (
    student: ConsoleUserItem,
    patch: {
      enabled_competitions?: CompetitionType[];
      campus_id?: string | null;
      assigned_track_code?: string | null;
    }
  ) => {
    setRowStatus((prev) => ({ ...prev, [student.id]: { state: 'saving' } }));
    try {
      const updated = await api.updateConsoleUser(student.id, patch);
      setStudentsRes((prev) =>
        prev
          ? {
              ...prev,
              items: prev.items.map((item) => (item.id === student.id ? updated : item)),
            }
          : prev
      );
      setRowStatus((prev) => ({
        ...prev,
        [student.id]: { state: 'saved', message: '已保存' },
      }));
      if (patch.campus_id !== undefined) {
        api.getConsoleCampuses().then(setCampuses).catch(() => {});
      }
      window.setTimeout(() => {
        setRowStatus((prev) => {
          if (prev[student.id]?.state !== 'saved') return prev;
          const next = { ...prev };
          delete next[student.id];
          return next;
        });
      }, 2200);
    } catch (err) {
      setRowStatus((prev) => ({
        ...prev,
        [student.id]: {
          state: 'error',
          message: err instanceof ApiError ? err.message : '保存失败',
        },
      }));
    }
  };

  const handleToggleStudentCompetition = (student: ConsoleUserItem, comp: CompetitionType) => {
    const current = student.enabled_competitions || ['oi'];
    const has = current.includes(comp);
    if (has && current.length <= 1) {
      setRowStatus((prev) => ({
        ...prev,
        [student.id]: { state: 'error', message: '至少保留 1 个科目' },
      }));
      return;
    }
    const next: CompetitionType[] = has
      ? current.filter((c) => c !== comp)
      : [...current, comp];
    patchStudentInline(student, { enabled_competitions: next });
  };

  const handleStudentSearch = (e: React.FormEvent) => {
    e.preventDefault();
    setPage(1);
    setQueryText(searchInput);
  };

  const students = studentsRes?.items || [];
  const totalStudents = studentsRes?.total || 0;
  const totalPages = Math.max(1, Math.ceil(totalStudents / pageSize));

  return (
    <div className="max-w-[1360px] w-full mx-auto px-6 py-6 space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-bold tracking-tight text-slate-900 dark:text-white">
          校区与科目授权
        </h1>
        <button
          type="button"
          onClick={openCreateCampus}
          className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5 shadow-sm transition-colors"
        >
          <Plus className="w-3.5 h-3.5" />
          新建校区
        </button>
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

      {/* Top Section: Multi-Campus Management */}
      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
            多校区管理（{campuses.length}）
          </h2>
        </div>

        {campusesLoading && campuses.length === 0 ? (
          <PageLoader compact />
        ) : campuses.length === 0 ? (
          <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-8 text-center text-xs text-slate-400">
            暂无校区记录
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
            {campuses.map((c) => (
              <div
                key={c.id}
                className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-4 shadow-card flex flex-col justify-between gap-4"
              >
                <div className="space-y-2">
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-center gap-2 min-w-0">
                      <div className="w-8 h-8 rounded-lg bg-blue-50 dark:bg-blue-950/60 text-blue-600 dark:text-blue-400 flex items-center justify-center shrink-0">
                        <Building2 className="w-4 h-4" />
                      </div>
                      <div className="min-w-0">
                        <div className="font-semibold text-sm text-slate-900 dark:text-white truncate">
                          {c.name}
                        </div>
                        <div className="font-mono text-[11px] text-slate-400">{c.code}</div>
                      </div>
                    </div>
                    <span
                      className={`px-2 py-0.5 rounded-full text-[11px] font-semibold shrink-0 ${
                        c.is_active
                          ? 'bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300'
                          : 'bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400'
                      }`}
                    >
                      {c.is_active ? '启用中' : '已停用'}
                    </span>
                  </div>

                  <div className="flex items-center gap-1.5 text-xs text-slate-500 dark:text-slate-400">
                    <MapPin className="w-3.5 h-3.5 shrink-0 text-slate-400" />
                    <span className="truncate">{c.address || '未填写地址'}</span>
                  </div>
                </div>

                <div className="pt-3 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between gap-2 text-xs">
                  <div className="flex items-center gap-3 text-slate-600 dark:text-slate-300 tabular-nums">
                    <span className="inline-flex items-center gap-1">
                      <GraduationCap className="w-3.5 h-3.5 text-slate-400" />
                      {c.teacher_count} 师
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <Users className="w-3.5 h-3.5 text-slate-400" />
                      {c.student_count} 生
                    </span>
                    <span className="text-slate-500 dark:text-slate-400">
                      {c.class_count} 班
                    </span>
                  </div>

                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => openEditCampus(c)}
                      className="h-7 px-2.5 rounded-md border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200 inline-flex items-center gap-1"
                    >
                      <Pencil className="w-3 h-3" />
                      编辑
                    </button>
                    <button
                      type="button"
                      disabled={togglingCampusId === c.id}
                      onClick={() => handleToggleCampusActive(c)}
                      className={`h-7 px-2.5 rounded-md border inline-flex items-center gap-1 disabled:opacity-50 ${
                        c.is_active
                          ? 'border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:text-red-600 hover:border-red-300'
                          : 'border-emerald-200 dark:border-emerald-800 text-emerald-700 dark:text-emerald-300 hover:bg-emerald-50 dark:hover:bg-emerald-950/30'
                      }`}
                    >
                      <Power className="w-3 h-3" />
                      {c.is_active ? '停用' : '启用'}
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Bottom Section: Student Subject Authorization & Track Allocation */}
      <section className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-800 flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
            学生科目授权与赛段分配
          </h2>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            <form onSubmit={handleStudentSearch} className="relative w-56">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="搜索学生账号/姓名..."
                className="w-full h-8 pl-8 pr-12 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 focus:outline-none focus:border-blue-500"
              />
              <button
                type="submit"
                className="absolute right-1 top-1/2 -translate-y-1/2 h-6 px-2 rounded bg-slate-100 dark:bg-slate-800 text-[11px] font-medium"
              >
                搜
              </button>
            </form>

            <select
              value={campusFilter}
              onChange={(e) => {
                setCampusFilter(e.target.value);
                setPage(1);
              }}
              className="h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-700 dark:text-slate-200"
            >
              <option value="">全部校区</option>
              {campuses.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </div>
        </div>

        {studentsLoading && !studentsRes ? (
          <PageLoader compact />
        ) : students.length === 0 ? (
          <div className="py-12 text-center text-xs text-slate-400">暂无匹配学生</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-100 dark:border-slate-800 text-slate-500 dark:text-slate-400 bg-slate-50/60 dark:bg-slate-950/40">
                  <th className="py-2.5 px-5 font-medium">学生</th>
                  <th className="py-2.5 px-4 font-medium">科目授权 (OI / LLM)</th>
                  <th className="py-2.5 px-4 font-medium">归属校区</th>
                  <th className="py-2.5 px-4 font-medium">分配赛段</th>
                  <th className="py-2.5 px-5 font-medium text-right">保存状态</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {students.map((stu) => {
                  const comps = stu.enabled_competitions || [];
                  const status = rowStatus[stu.id];
                  const saving = status?.state === 'saving';

                  return (
                    <tr
                      key={stu.id}
                      className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40 transition-colors"
                    >
                      <td className="py-3 px-5">
                        <div className="font-semibold text-slate-900 dark:text-white">
                          {stu.display_name}
                        </div>
                        <div className="font-mono text-[11px] text-slate-400">
                          {stu.username}
                          {stu.expires_at ? ` · ${stu.expires_at.slice(0, 10)}` : ''}
                        </div>
                      </td>
                      <td className="py-3 px-4">
                        <div className="inline-flex items-center gap-1.5">
                          {(['oi', 'llm'] as CompetitionType[]).map((comp) => {
                            const active = comps.includes(comp);
                            return (
                              <button
                                key={comp}
                                type="button"
                                disabled={saving}
                                onClick={() => handleToggleStudentCompetition(stu, comp)}
                                className={`h-7 px-2.5 rounded-lg border font-mono text-[11px] font-semibold uppercase transition-colors disabled:opacity-50 ${
                                  active
                                    ? comp === 'oi'
                                      ? 'border-blue-600 bg-blue-600 text-white'
                                      : 'border-purple-600 bg-purple-600 text-white'
                                    : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-500 dark:text-slate-400 hover:border-slate-300'
                                }`}
                              >
                                {comp}
                              </button>
                            );
                          })}
                        </div>
                      </td>
                      <td className="py-3 px-4">
                        <select
                          disabled={saving}
                          value={stu.campus_id || ''}
                          onChange={(e) =>
                            patchStudentInline(stu, { campus_id: e.target.value || null })
                          }
                          className="h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-700 dark:text-slate-200 min-w-[140px] disabled:opacity-50"
                        >
                          <option value="">未分配校区</option>
                          {campuses.map((c) => (
                            <option key={c.id} value={c.id}>
                              {c.name}
                            </option>
                          ))}
                        </select>
                      </td>
                      <td className="py-3 px-4">
                        <select
                          disabled={saving}
                          value={stu.assigned_track_code || ''}
                          onChange={(e) =>
                            patchStudentInline(stu, {
                              assigned_track_code: e.target.value || null,
                            })
                          }
                          className="h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-700 dark:text-slate-200 min-w-[180px] disabled:opacity-50"
                        >
                          <option value="">未指定赛段</option>
                          {!tracks.some((t) => t.code === 'oi_cpp_0') && (
                            <option value="oi_cpp_0">Phase 0 · 零基础启蒙</option>
                          )}
                          {tracks.map((t) => (
                            <option key={t.code} value={t.code}>
                              {t.name}
                            </option>
                          ))}
                        </select>
                      </td>
                      <td className="py-3 px-5 text-right whitespace-nowrap">
                        {status?.state === 'saving' && (
                          <span className="text-slate-400">保存中...</span>
                        )}
                        {status?.state === 'saved' && (
                          <span className="inline-flex items-center gap-1 text-emerald-600 dark:text-emerald-400 font-semibold">
                            <CheckCircle2 className="w-3.5 h-3.5" />
                            {status.message}
                          </span>
                        )}
                        {status?.state === 'error' && (
                          <span className="text-red-600 dark:text-red-400 font-medium">
                            {status.message}
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination */}
        <div className="px-5 py-3 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
          <span className="tabular-nums">
            共 {totalStudents} 名学生 · 第 {page} / {totalPages} 页
          </span>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={page <= 1 || studentsLoading}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="h-7 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-40 inline-flex items-center gap-1"
            >
              <ChevronLeft className="w-3.5 h-3.5" />
              上一页
            </button>
            <button
              type="button"
              disabled={page >= totalPages || studentsLoading}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              className="h-7 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-40 inline-flex items-center gap-1"
            >
              下一页
              <ChevronRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </section>

      {/* Campus Create / Edit Modal */}
      {campusModalOpen && (
        <div className="fixed inset-0 z-50 bg-slate-950/45 backdrop-blur-[1px] flex items-center justify-center p-4">
          <div className="w-full max-w-md rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-elevated overflow-hidden">
            <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
              <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                {editingCampus ? '编辑校区' : '新建校区'}
              </h2>
              <button
                type="button"
                onClick={() => setCampusModalOpen(false)}
                className="w-7 h-7 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 flex items-center justify-center text-slate-400"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleSaveCampus} className="p-5 space-y-4 text-xs">
              {campusFormError && (
                <div className="rounded-lg border border-red-200 dark:border-red-900 bg-red-50 dark:bg-red-950/40 px-3 py-2 text-red-700 dark:text-red-300">
                  {campusFormError}
                </div>
              )}

              <div>
                <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1">
                  校区名称 *
                </label>
                <input
                  required
                  value={campusName}
                  onChange={(e) => setCampusName(e.target.value)}
                  placeholder="如 海淀中关村校区"
                  className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                />
              </div>

              <div>
                <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1">
                  校区编码 *
                </label>
                <input
                  required
                  disabled={Boolean(editingCampus)}
                  value={campusCode}
                  onChange={(e) => setCampusCode(e.target.value)}
                  placeholder="如 haidian_01"
                  className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 disabled:bg-slate-100 dark:disabled:bg-slate-800 font-mono"
                />
              </div>

              <div>
                <label className="block font-medium text-slate-600 dark:text-slate-300 mb-1">
                  地址（可选）
                </label>
                <input
                  value={campusAddress}
                  onChange={(e) => setCampusAddress(e.target.value)}
                  placeholder="详细校区地址"
                  className="w-full h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950"
                />
              </div>

              <label className="inline-flex items-center gap-2 cursor-pointer text-slate-700 dark:text-slate-200 font-medium">
                <input
                  type="checkbox"
                  checked={campusActive}
                  onChange={(e) => setCampusActive(e.target.checked)}
                  className="rounded border-slate-300 text-blue-600"
                />
                启用该校区
              </label>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setCampusModalOpen(false)}
                  className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 font-medium"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={campusSaving}
                  className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white font-semibold"
                >
                  {campusSaving ? '保存中...' : '保存'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

export default ConsoleCampusesPage;
