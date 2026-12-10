import React from 'react';

interface PageLoaderProps {
  compact?: boolean;
}

export const PageLoader: React.FC<PageLoaderProps> = ({ compact = false }) => {
  return (
    <div
      className={`flex items-center justify-center w-full ${
        compact ? 'py-10' : 'min-h-[320px]'
      }`}
    >
      <div className="h-6 w-6 rounded-full border-2 border-slate-200 dark:border-slate-700 border-t-blue-600 dark:border-t-blue-400 animate-spin" />
    </div>
  );
};

export default PageLoader;
