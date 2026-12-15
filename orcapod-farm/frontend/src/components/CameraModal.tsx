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
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-950/85 backdrop-blur-sm p-4">
      <div className="w-full max-w-2xl rounded-2xl border border-zinc-700 bg-zinc-900 shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between px-5 py-4 border-b border-zinc-800">
          <div className="flex items-center gap-2.5">
            <Video className="w-5 h-5 text-purple-400" />
            <div>
              <h3 className="text-base font-bold text-white">{printer.name} — Live Camera</h3>
              <p className="text-xs text-zinc-400">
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
            className="p-1.5 rounded-lg text-zinc-400 hover:text-white hover:bg-zinc-800 cursor-pointer"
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
                      ? "border-purple-500 bg-purple-500/15 text-purple-300"
                      : "border-zinc-700 text-zinc-400"
                  }`}
                >
                  Live Video
                </button>
                <button
                  type="button"
                  onClick={() => setViewMode("snapshot")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-medium cursor-pointer border ${
                    viewMode === "snapshot"
                      ? "border-purple-500 bg-purple-500/15 text-purple-300"
                      : "border-zinc-700 text-zinc-400"
                  }`}
                >
                  Snapshot (3s)
                </button>
              </div>
              {viewMode === "snapshot" && (
                <button
                  type="button"
                  onClick={() => setSnapTick((t) => t + 1)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-zinc-700 text-xs text-zinc-300 hover:bg-zinc-800 cursor-pointer"
                >
                  <RefreshCw className="w-3.5 h-3.5" /> Refresh Frame
                </button>
              )}
            </div>
          )}

          {cameraQuery.isLoading ? (
            <div className="h-72 rounded-xl border border-zinc-800 bg-zinc-950 flex flex-col items-center justify-center text-sm text-zinc-400 gap-2">
              <Loader2 className="w-6 h-6 animate-spin text-purple-400" />
              Connecting to camera...
            </div>
          ) : !info || !info.has_camera || info.mode === "go2rtc_offline" ? (
            <div className="h-64 rounded-xl border border-dashed border-zinc-700 bg-zinc-950/70 p-6 flex flex-col items-center justify-center text-center space-y-2">
              <VideoOff className="w-8 h-8 text-zinc-500" />
              <p className="text-sm font-medium text-white">Camera stream not active</p>
              <p className="text-xs text-zinc-400 max-w-md">
                {info?.note ??
                  "Set a Camera Stream URL in Farm Setup or enable go2rtc in Docker Compose to view Bambu RTSPS and printer webcams."}
              </p>
            </div>
          ) : viewMode === "snapshot" && info.snapshot_url ? (
            <div className="rounded-xl border border-zinc-800 bg-black overflow-hidden flex items-center justify-center min-h-[18rem]">
              <img
                src={`${info.snapshot_url}?t=${snapTick}`}
                alt={`${printer.name} snapshot`}
                className="w-full max-h-[60vh] object-contain"
              />
            </div>
          ) : info.mode === "go2rtc" && info.stream_url ? (
            <div className="rounded-xl border border-zinc-800 bg-black overflow-hidden">
              <iframe
                src={info.stream_url}
                title={`${printer.name} camera`}
                className="w-full h-80 sm:h-96 border-0"
                allow="autoplay; fullscreen"
              />
            </div>
          ) : info.stream_url && !streamError ? (
            <div className="rounded-xl border border-zinc-800 bg-black overflow-hidden flex items-center justify-center min-h-[18rem]">
              <img
                src={info.stream_url}
                alt={`${printer.name} live feed`}
                onError={() => setStreamError(true)}
                className="w-full max-h-[60vh] object-contain"
              />
            </div>
          ) : (
            <div className="h-64 rounded-xl border border-zinc-800 bg-zinc-950 p-6 flex flex-col items-center justify-center text-center space-y-2">
              <Camera className="w-8 h-8 text-amber-400" />
              <p className="text-sm text-white">Unable to reach direct MJPEG stream</p>
              <p className="text-xs text-zinc-400">
                Verify the printer is powered on and its webcam endpoint is reachable on the LAN.
              </p>
            </div>
          )}

          {info?.note && info.has_camera && info.mode !== "go2rtc_offline" && (
            <p className="text-[11px] text-zinc-400">{info.note}</p>
          )}
        </div>
      </div>
    </div>
  );
}
