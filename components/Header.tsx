import React from 'react';
import { 
  Download, 
  Share2,
  Sparkles
} from 'lucide-react';

interface HeaderProps {
    filename: string;
    hasImage: boolean;
}

export const Header: React.FC<HeaderProps> = ({ filename, hasImage }) => {
  return (
    <header className="h-14 bg-[#18181b] border-b border-zinc-800 flex items-center justify-between px-4 shrink-0 z-20">
      {/* Left: Logo */}
      <div className="flex items-center gap-3">
        <div className="w-8 h-8 bg-gradient-to-br from-fuchsia-600 to-purple-600 rounded-lg flex items-center justify-center text-white shadow-lg shadow-purple-500/20">
          <Sparkles size={18} strokeWidth={2.5} />
        </div>
        <span className="font-bold text-gray-100 text-lg tracking-tight">MARIO<span className="text-fuchsia-500"> AI</span></span>
      </div>

      {/* Center: Filename */}
      <div className="flex items-center gap-4">
        <div className="hidden lg:block text-sm font-medium text-gray-400">
          {hasImage ? filename : "Chưa chọn ảnh"}
        </div>
      </div>

      {/* Right: Actions */}
      <div className="flex items-center gap-3">
        <button disabled={!hasImage} className={`px-4 py-1.5 text-sm font-medium rounded-md transition-colors border ${hasImage ? 'bg-zinc-800 hover:bg-zinc-700 text-gray-300 border-zinc-700' : 'bg-zinc-900 text-zinc-600 border-zinc-800 cursor-not-allowed'}`}>
            Lưu
        </button>

        <button disabled={!hasImage} className={`px-4 py-1.5 rounded-md text-sm font-medium flex items-center gap-2 shadow-lg transition-all ${hasImage ? 'bg-fuchsia-600 hover:bg-fuchsia-700 text-white shadow-fuchsia-500/20' : 'bg-zinc-800 text-zinc-600 shadow-none cursor-not-allowed'}`}>
          Tải xuống
        </button>
        
        <button disabled={!hasImage} className={`p-2 rounded-md border transition-colors ${hasImage ? 'text-gray-400 hover:text-white bg-zinc-800 hover:bg-zinc-700 border-zinc-700' : 'text-zinc-700 bg-zinc-900 border-zinc-800 cursor-not-allowed'}`}>
            <Share2 size={18} />
        </button>
      </div>
    </header>
  );
};