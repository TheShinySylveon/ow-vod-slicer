import { useState } from "react";
import { FilePlay, Upload, X } from "lucide-react";
import { formatBytes } from "../../utils/time";

const DEFAULT_ACCEPT_TYPES = [".mp4", ".mkv", ".mov", ".webm", ".flv"];
const DEFAULT_MAX_SIZE = 50 * 1024 * 1024 * 1024; // 50 GB

/**
 * Drag-and-drop / click-to-browse file picker with extension and size
 * validation. In `multiple` mode it calls `onFiles(validFiles)`, otherwise
 * `onFile(file)`. Shows the picked file(s) afterwards with a clear button.
 */
export default function FileDropZone({
  onFile,
  onFiles,
  multiple = false,
  acceptTypes = DEFAULT_ACCEPT_TYPES,
  label = "Drop your file here",
  sublabel,
  maxSize = DEFAULT_MAX_SIZE,
  compact = false,
}) {
  const [isDragging, setIsDragging] = useState(false);
  const [selectedFile, setSelectedFile] = useState(null);
  const [selectedFiles, setSelectedFiles] = useState([]);
  const [error, setError] = useState(null);

  const handleDragEnter = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(true);
  };

  const handleDragLeave = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
  };

  const handleDragOver = (e) => {
    e.preventDefault();
    e.stopPropagation();
  };

  const validateFile = (file) => {
    const ext = "." + file.name.split(".").pop().toLowerCase();
    if (!acceptTypes.includes(ext)) {
      setError(`Unsupported format. Try: ${acceptTypes.join(", ")}`);
      return false;
    }
    if (file.size > maxSize) {
      setError(`Too large -- max ${Math.round(maxSize / 1024 / 1024 / 1024)} GB`);
      return false;
    }
    setError(null);
    return true;
  };

  const handleFiles = (fileList) => {
    const files = Array.from(fileList);
    if (multiple && onFiles) {
      const valid = files.filter(validateFile);
      if (valid.length > 0) {
        setSelectedFiles(valid);
        onFiles(valid);
      }
    } else {
      const file = files[0];
      if (file && validateFile(file)) {
        setSelectedFile(file);
        if (onFile) onFile(file);
      }
    }
  };

  const handleDrop = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
    const files = e.dataTransfer.files;
    if (files.length > 0) handleFiles(files);
  };

  const handleInputChange = (e) => {
    const files = e.target.files;
    if (files.length > 0) handleFiles(files);
  };

  const clearSelection = () => {
    setSelectedFile(null);
    setSelectedFiles([]);
    setError(null);
  };

  const acceptAttr = acceptTypes.map((t) => (t.startsWith(".") ? t.slice(1) : t)).join(",");

  const hasSelection = multiple ? selectedFiles.length > 0 : selectedFile;

  return (
    <div className="w-full">
      {hasSelection ? (
        multiple && selectedFiles.length > 0 ? (
          <div className="space-y-2">
            {selectedFiles.map((file, index) => (
              <div
                key={index}
                className="border border-slate-700/50 rounded-xl p-3 bg-slate-800/30 hover:bg-slate-800/50 transition-colors"
              >
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-3 flex-1">
                    <FilePlay className="text-purple-400 flex-shrink-0" size={18} />
                    <div className="text-left min-w-0">
                      <p className="text-slate-100 font-medium truncate text-sm">{file.name}</p>
                      <p className="text-slate-500 text-xs">{formatBytes(file.size)}</p>
                    </div>
                  </div>
                </div>
              </div>
            ))}
            <button
              onClick={clearSelection}
              className="flex items-center gap-1.5 text-sm text-slate-400 hover:text-slate-200 transition-colors mt-1"
            >
              <X size={14} /> Clear all
            </button>
          </div>
        ) : (
          <div className="border border-slate-700/50 rounded-xl p-4 bg-slate-800/30 hover:bg-slate-800/50 transition-colors">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-3 flex-1">
                <FilePlay className="text-purple-400 flex-shrink-0" size={22} />
                <div className="text-left min-w-0">
                  <p className="text-slate-100 font-medium truncate text-sm">{selectedFile.name}</p>
                  <p className="text-slate-500 text-xs">{formatBytes(selectedFile.size)}</p>
                </div>
              </div>
              <button
                onClick={clearSelection}
                className="p-1.5 hover:bg-slate-700 rounded-lg transition-colors flex-shrink-0 ml-2"
                title="Clear selection"
              >
                <X className="text-slate-500 hover:text-slate-300" size={18} />
              </button>
            </div>
          </div>
        )
      ) : (
        <label>
          <div
            onDragEnter={handleDragEnter}
            onDragLeave={handleDragLeave}
            onDragOver={handleDragOver}
            onDrop={handleDrop}
            className={`border-2 border-dashed rounded-xl ${compact ? "p-5" : "p-10"} text-center cursor-pointer transition-all duration-200 ${isDragging ? "border-purple-500 bg-purple-500/10 scale-[1.01]" : "border-slate-700/60 bg-slate-800/30 hover:bg-slate-800/50 hover:border-slate-600"}`}
          >
            <div
              className={`mx-auto mb-3 w-12 h-12 rounded-xl flex items-center justify-center transition-colors ${isDragging ? "bg-purple-500/20 text-purple-400" : "bg-slate-800 text-slate-500"}`}
            >
              <Upload size={24} />
            </div>
            <p className="text-slate-200 font-medium">{label}</p>
            {sublabel && <p className="text-slate-500 text-sm mt-1.5">{sublabel}</p>}
            {!sublabel && <p className="text-slate-500 text-sm mt-1.5">or click to browse</p>}
          </div>
          <input type="file" accept={acceptAttr} multiple={multiple} onChange={handleInputChange} className="hidden" />
        </label>
      )}
      {error && (
        <div className="mt-2 px-3 py-2 bg-red-500/10 border border-red-500/30 rounded-lg text-red-300 text-sm">
          {error}
        </div>
      )}
    </div>
  );
}
