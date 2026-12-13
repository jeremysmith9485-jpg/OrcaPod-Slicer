#pragma once

#include <atomic>
#include <boost/filesystem/path.hpp>
#include <functional>
#include <mutex>
#include <string>

namespace Slic3r {
namespace OrcaPod {

struct BridgeConfig {
    bool use_remote = false;
    int embedded_port = 18420;
    std::string remote_url = "http://localhost:8080";
    std::string sliced_output_dir;
    int slicer_workers = 1;
    bool auto_slice = true;
    bool auto_farm_on_slice = true;
    bool require_loaded_filament = false;
};

struct IngestResult {
    bool ok = false;
    int http_status = 0;
    std::string response_body;
    std::string error_message;
};

/// Singleton manager for the bundled OrcaPod Farm Engine (or remote shop server)
/// and async .3mf upload to POST /api/ingest/orcaslicer.
class Engine {
public:
    static Engine& instance();

    Engine(const Engine&) = delete;
    Engine& operator=(const Engine&) = delete;

    BridgeConfig config() const;
    void save_config(const BridgeConfig& cfg);

    std::string active_base_url() const;
    std::string active_sliced_output_dir() const;
    bool is_ready() const;
    std::string last_error() const;

    bool check_health_once(int timeout_sec = 1) const;
    void start_async();
    bool ensure_running_blocking(int timeout_ms = 25000);
    void stop();

    void ingest_plate_async(
        const boost::filesystem::path& threemf_path,
        const std::string& project_name,
        bool auto_slice,
        std::function<void(const IngestResult&)> on_complete);

private:
    Engine() = default;
    ~Engine();

    boost::filesystem::path config_file_path() const;
    boost::filesystem::path engine_data_dir() const;
    boost::filesystem::path default_sliced_output_dir() const;
    boost::filesystem::path find_server_binary() const;
    std::string find_slicer_binary() const;
    bool is_child_alive_locked() const;
    void terminate_child_locked();

    mutable std::mutex m_cfg_mutex;
    BridgeConfig m_cfg;
    bool m_cfg_loaded = false;

    mutable std::mutex m_proc_mutex;
    std::atomic<bool> m_ready{ false };
    std::atomic<bool> m_starting{ false };
    std::string m_last_error;

#ifdef _WIN32
    void* m_process_handle = nullptr;
    void* m_job_handle = nullptr;
#else
    long long m_child_pid = -1;
#endif
};

} // namespace OrcaPod
} // namespace Slic3r
