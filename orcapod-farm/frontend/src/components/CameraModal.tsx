import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Camera, Loader2, RefreshCw, Video, VideoOff, X } from "lucide-react";
import { api } from "../api/client";
import type { Printer } from "../api/types";

interface CameraModalProps {
  printer: Printer;
  onClose: () => void;
}

export function CameraModal({ printer, onClose }: CameraModalProps) {
  const [viewMode, setViewMode] = useState<"stream" | "snapshot">("stream");
  const [snapTick, setSnapTick] = useState(0);
  const [streamError, setStreamError] = useState(false);

  const cameraQuery = useQuery({
    queryKey: ["printer-camera", printer.id],
    queryFn: () => api.getPrinterCamera(printer.id),
  });

  const info = cameraQuery.data;

  // Auto-refresh snapshot every 3s when in snapshot view
  useEffect(() => {
    if (viewMode !== "snapshot" || !info?.snapshot_url) return;
    const timer = window.setInterval(() => setSnapTick((t) => t + 1), 3000);
    return () => window.clearInterval(timer);
  }, [viewMode, info?.snapshot_url]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/85 backdrop-blur-sm p-4">
      <div className="w-full max-w-2xl rounded-2xl border border-slate-700 bg-slate-900 shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between px-5 py-4 border-b border-slate-800">
          <div className="flex items-center gap-2.5">
            <Video className="w-5 h-5 text-cyan-400" />
            <div>
              <h3 className="text-base font-bold text-white">{printer.name} — Live Camera</h3>
              <p className="text-xs text-slate-400">
                {info?.mode === "go2rtc"
                  ? "go2rtc Low-Latency Stream"
                  : info?.mode === "mjpeg"
                  ? "Direct MJPEG Stream"
                  : "Camera Status"}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="p-5 space-y-4">
          {info?.snapshot_url && info.stream_url && (
            <div className="flex items-center justify-between gap-2">
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setStreamError(false);
                    setViewMode("stream");
                  }}
                  className={`px-3 py-1.5 rounded-lg text-xs font-medium cursor-pointer border ${
                    viewMode === "stream"
                      ? "border-cyan-500 bg-cyan-500/15 text-cyan-300"
                      : "border-slate-700 text-slate-400"
                  }`}
                >
                  Live Video
                </button>
                <button
                  type="button"
                  onClick={() => setViewMode("snapshot")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-medium cursor-pointer border ${
                    viewMode === "snapshot"
                      ? "border-cyan-500 bg-cyan-500/15 text-cyan-300"
                      : "border-slate-700 text-slate-400"
                  }`}
                >
                  Snapshot (3s)
                </button>
              </div>
              {viewMode === "snapshot" && (
                <button
                  type="button"
                  onClick={() => setSnapTick((t) => t + 1)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-700 text-xs text-slate-300 hover:bg-slate-800 cursor-pointer"
                >
                  <RefreshCw className="w-3.5 h-3.5" /> Refresh Frame
                </button>
              )}
            </div>
          )}

          {cameraQuery.isLoading ? (
            <div className="h-72 rounded-xl border border-slate-800 bg-slate-950 flex flex-col items-center justify-center text-sm text-slate-400 gap-2">
              <Loader2 className="w-6 h-6 animate-spin text-cyan-400" />
              Connecting to camera...
            </div>
          ) : !info || !info.has_camera || info.mode === "go2rtc_offline" ? (
            <div className="h-64 rounded-xl border border-dashed border-slate-700 bg-slate-950/70 p-6 flex flex-col items-center justify-center text-center space-y-2">
              <VideoOff className="w-8 h-8 text-slate-500" />
              <p className="text-sm font-medium text-white">Camera stream not active</p>
              <p className="text-xs text-slate-400 max-w-md">
                {info?.note ??
                  "Set a Camera Stream URL in Farm Setup or enable go2rtc in Docker Compose to view Bambu RTSPS and printer webcams."}
              </p>
            </div>
          ) : viewMode === "snapshot" && info.snapshot_url ? (
            <div className="rounded-xl border border-slate-800 bg-black overflow-hidden flex items-center justify-center min-h-[18rem]">
              <img
                src={`${info.snapshot_url}?t=${snapTick}`}
                alt={`${printer.name} snapshot`}
                className="w-full max-h-[60vh] object-contain"
              />
            </div>
          ) : info.mode === "go2rtc" && info.stream_url ? (
            <div className="rounded-xl border border-slate-800 bg-black overflow-hidden">
              <iframe
                src={info.stream_url}
                title={`${printer.name} camera`}
                className="w-full h-80 sm:h-96 border-0"
                allow="autoplay; fullscreen"
              />
            </div>
          ) : info.stream_url && !streamError ? (
            <div className="rounded-xl border border-slate-800 bg-black overflow-hidden flex items-center justify-center min-h-[18rem]">
              <img
                src={info.stream_url}
                alt={`${printer.name} live feed`}
                onError={() => setStreamError(true)}
                className="w-full max-h-[60vh] object-contain"
              />
            </div>
          ) : (
            <div className="h-64 rounded-xl border border-slate-800 bg-slate-950 p-6 flex flex-col items-center justify-center text-center space-y-2">
              <Camera className="w-8 h-8 text-amber-400" />
              <p className="text-sm text-white">Unable to reach direct MJPEG stream</p>
              <p className="text-xs text-slate-400">
                Verify the printer is powered on and its webcam endpoint is reachable on the LAN.
              </p>
            </div>
          )}

          {info?.note && info.has_camera && info.mode !== "go2rtc_offline" && (
            <p className="text-[11px] text-slate-400">{info.note}</p>
          )}
        </div>
      </div>
    </div>
  );
}
