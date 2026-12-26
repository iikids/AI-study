import React, { useEffect, useState } from 'react';

interface ServerConfigModalProps {
  open: boolean;
  onClose: () => void;
}

export const ServerConfigModal: React.FC<ServerConfigModalProps> = ({ open, onClose }) => {
  const [serverUrl, setServerUrl] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open || !window.desktopExam) return;
    setError(null);
    window.desktopExam
      .getServerUrl()
      .then(setServerUrl)
      .catch(() => setServerUrl(''));
  }, [open]);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!window.desktopExam) return;
    setSaving(true);
    setError(null);
    try {
      const res = await window.desktopExam.setServerUrl(serverUrl.trim());
      if (!res.ok) {
        setError('请输入有效的 http:// 或 https:// 地址');
      } else {
        onClose();
      }
    } catch {
      setError('保存失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/40 backdrop-blur-[1px] flex items-center justify-center p-4">
      <form
        onSubmit={handleSubmit}
        className="w-full max-w-sm rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-5 shadow-elevated space-y-4"
      >
        <div className="text-sm font-semibold text-slate-900 dark:text-slate-100">
          服务器地址
        </div>
        <input
          type="url"
          required
          value={serverUrl}
          onChange={(e) => setServerUrl(e.target.value)}
          placeholder="http://47.103.86.6"
          className="w-full h-9 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-sm font-mono focus:outline-none focus:border-blue-500"
        />
        {error && <div className="text-xs text-red-600">{error}</div>}
        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="px-3 py-1.5 text-xs font-medium rounded-lg border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300"
          >
            取消
          </button>
          <button
            type="submit"
            disabled={saving}
            className="px-3.5 py-1.5 text-xs font-medium rounded-lg bg-blue-600 hover:bg-blue-700 text-white disabled:opacity-50"
          >
            {saving ? '保存中...' : '保存并重载'}
          </button>
        </div>
      </form>
    </div>
  );
};

export default ServerConfigModal;
