#include "OrcaPodEngine.hpp"
#include "Http.hpp"

#include "libslic3r/Utils.hpp"

#include <boost/filesystem/operations.hpp>
#include <boost/log/trivial.hpp>
#include <nlohmann/json.hpp>

#include <chrono>
#include <cstdlib>
#include <fstream>
#include <thread>

#ifdef _WIN32
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <fcntl.h>
#include <signal.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#ifdef __linux__
#include <sys/prctl.h>
#endif
#endif

namespace fs = boost::filesystem;
using json = nlohmann::json;

namespace Slic3r {
namespace OrcaPod {

namespace {

std::string normalize_url(std::string url)
{
    while (!url.empty() && url.back() == '/') {
        url.pop_back();
    }
    return url.empty() ? std::string("http://localhost:8080") : url;
}

#ifdef _WIN32
std::wstring utf8_to_wide(const std::string& utf8)
{
    if (utf8.empty()) {
        return std::wstring();
    }
    int len = MultiByteToWideChar(CP_UTF8, 0, utf8.c_str(), -1, nullptr, 0);
    if (len <= 0) {
        return std::wstring();
    }
    std::wstring out(static_cast<size_t>(len - 1), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, utf8.c_str(), -1, &out[0], len);
    return out;
}

std::string wide_to_utf8(const std::wstring& wide)
{
    if (wide.empty()) {
        return std::string();
    }
    int len = WideCharToMultiByte(CP_UTF8, 0, wide.c_str(), -1, nullptr, 0, nullptr, nullptr);
    if (len <= 0) {
        return std::string();
    }
    std::string out(static_cast<size_t>(len - 1), '\0');
    WideCharToMultiByte(CP_UTF8, 0, wide.c_str(), -1, &out[0], len, nullptr, nullptr);
    return out;
}
#endif

} // namespace

Engine& Engine::instance()
{
    static Engine inst;
    return inst;
}

Engine::~Engine()
{
    stop();
}

fs::path Engine::config_file_path() const
{
    return fs::path(Slic3r::data_dir()) / "orcapod" / "bridge_config.json";
}

fs::path Engine::engine_data_dir() const
{
    return fs::path(Slic3r::data_dir()) / "orcapod" / "data";
}

fs::path Engine::default_sliced_output_dir() const
{
#ifdef _WIN32
    const char* home_env = std::getenv("USERPROFILE");
#else
    const char* home_env = std::getenv("HOME");
#endif
    if (home_env != nullptr && *home_env != '\0') {
        const fs::path docs = fs::path(home_env) / "Documents";
        if (fs::exists(docs)) {
            return docs / "OrcaPod Sliced Files";
        }
    }
    return engine_data_dir() / "sliced_files";
}

BridgeConfig Engine::config() const
{
    std::lock_guard<std::mutex> lock(m_cfg_mutex);
    if (!m_cfg_loaded) {
        BridgeConfig loaded;
        loaded.sliced_output_dir = default_sliced_output_dir().string();
        const fs::path path = config_file_path();
        if (fs::exists(path)) {
            try {
                std::ifstream in(path.string(), std::ios::binary);
                json doc;
                in >> doc;
                if (doc.contains("use_remote") && doc["use_remote"].is_boolean())
                    loaded.use_remote = doc["use_remote"].get<bool>();
                if (doc.contains("embedded_port") && doc["embedded_port"].is_number_integer())
                    loaded.embedded_port = doc["embedded_port"].get<int>();
                if (doc.contains("remote_url") && doc["remote_url"].is_string())
                    loaded.remote_url = doc["remote_url"].get<std::string>();
                if (doc.contains("sliced_output_dir") && doc["sliced_output_dir"].is_string()) {
                    const std::string dir_str = doc["sliced_output_dir"].get<std::string>();
                    if (!dir_str.empty())
                        loaded.sliced_output_dir = dir_str;
                }
                if (doc.contains("slicer_workers") && doc["slicer_workers"].is_number_integer())
                    loaded.slicer_workers = doc["slicer_workers"].get<int>();
                if (doc.contains("auto_slice") && doc["auto_slice"].is_boolean())
                    loaded.auto_slice = doc["auto_slice"].get<bool>();
                if (doc.contains("auto_farm_on_slice") && doc["auto_farm_on_slice"].is_boolean())
                    loaded.auto_farm_on_slice = doc["auto_farm_on_slice"].get<bool>();
                if (doc.contains("require_loaded_filament") && doc["require_loaded_filament"].is_boolean())
                    loaded.require_loaded_filament = doc["require_loaded_filament"].get<bool>();
            } catch (const std::exception& e) {
                BOOST_LOG_TRIVIAL(warning) << "OrcaPod: failed reading bridge_config.json: " << e.what();
            }
        }
        if (const char* env_url = std::getenv("ORCAPOD_URL")) {
            if (*env_url != '\0') {
                loaded.use_remote = true;
                loaded.remote_url = env_url;
            }
        }
        loaded.remote_url = normalize_url(loaded.remote_url);
        if (loaded.embedded_port < 1024 || loaded.embedded_port > 65535) {
            loaded.embedded_port = 18420;
        }
        if (loaded.sliced_output_dir.empty()) {
            loaded.sliced_output_dir = default_sliced_output_dir().string();
        }
        loaded.slicer_workers = std::max(1, std::min(4, loaded.slicer_workers));
        const_cast<Engine*>(this)->m_cfg = loaded;
        const_cast<Engine*>(this)->m_cfg_loaded = true;
    }
    return m_cfg;
}

void Engine::save_config(const BridgeConfig& cfg)
{
    BridgeConfig clean = cfg;
    clean.remote_url = normalize_url(clean.remote_url);
    if (clean.embedded_port < 1024 || clean.embedded_port > 65535) {
        clean.embedded_port = 18420;
    }
    if (clean.sliced_output_dir.empty()) {
        clean.sliced_output_dir = default_sliced_output_dir().string();
    }
    clean.slicer_workers = std::max(1, std::min(4, clean.slicer_workers));

    {
        std::lock_guard<std::mutex> lock(m_cfg_mutex);
        m_cfg = clean;
        m_cfg_loaded = true;
    }

    try {
        const fs::path path = config_file_path();
        fs::create_directories(path.parent_path());
        json doc = {
            {"use_remote", clean.use_remote},
            {"embedded_port", clean.embedded_port},
            {"remote_url", clean.remote_url},
            {"sliced_output_dir", clean.sliced_output_dir},
            {"slicer_workers", clean.slicer_workers},
            {"auto_slice", clean.auto_slice},
            {"auto_farm_on_slice", clean.auto_farm_on_slice},
            {"require_loaded_filament", clean.require_loaded_filament},
        };
        std::ofstream out(path.string(), std::ios::binary | std::ios::trunc);
        out << doc.dump(2) << "\n";
    } catch (const std::exception& e) {
        BOOST_LOG_TRIVIAL(error) << "OrcaPod: failed saving bridge_config.json: " << e.what();
    }
}

std::string Engine::active_base_url() const
{
    const BridgeConfig cfg = config();
    if (cfg.use_remote) {
        return normalize_url(cfg.remote_url);
    }
    return "http://127.0.0.1:" + std::to_string(cfg.embedded_port);
}

std::string Engine::active_sliced_output_dir() const
{
    const BridgeConfig cfg = config();
    return cfg.sliced_output_dir.empty()
        ? default_sliced_output_dir().string()
        : cfg.sliced_output_dir;
}

bool Engine::is_ready() const
{
    return m_ready.load(std::memory_order_acquire);
}

std::string Engine::last_error() const
{
    std::lock_guard<std::mutex> lock(m_proc_mutex);
    return m_last_error;
}

fs::path Engine::find_server_binary() const
{
    if (const char* env_bin = std::getenv("ORCAPOD_SERVER_BIN")) {
        if (*env_bin != '\0') {
            fs::path p(env_bin);
            if (fs::exists(p)) {
                return p;
            }
        }
    }

    const fs::path res_dir(Slic3r::resources_dir());
#ifdef _WIN32
    const char* exe_name = "orcapod-server.exe";
#else
    const char* exe_name = "orcapod-server";
#endif
    const fs::path candidates[] = {
        res_dir / "orcapod-engine" / exe_name,
        res_dir.parent_path() / "orcapod-engine" / exe_name,
    };
    for (const fs::path& cand : candidates) {
        if (fs::exists(cand)) {
            return cand;
        }
    }
    return fs::path();
}

std::string Engine::find_slicer_binary() const
{
#ifdef _WIN32
    wchar_t buf[MAX_PATH * 4]{};
    DWORD n = GetModuleFileNameW(nullptr, buf, static_cast<DWORD>(sizeof(buf) / sizeof(wchar_t)));
    if (n > 0) {
        return wide_to_utf8(std::wstring(buf, n));
    }
    return std::string();
#else
    const fs::path res_dir(Slic3r::resources_dir());
    const fs::path app_run = res_dir.parent_path() / "AppRun";
    if (fs::exists(app_run)) {
        return app_run.string();
    }
    const fs::path bin_orca = res_dir.parent_path() / "bin" / "orca-slicer";
    if (fs::exists(bin_orca)) {
        return bin_orca.string();
    }
    boost::system::error_code ec;
    fs::path self = fs::read_symlink("/proc/self/exe", ec);
    if (!ec && fs::exists(self)) {
        return self.string();
    }
    return std::string();
#endif
}

bool Engine::check_health_once(int timeout_sec) const
{
    const std::string url = active_base_url() + "/api/health";
    bool ok = false;
    Http::get(url)
        .timeout_connect(timeout_sec)
        .timeout_max(timeout_sec + 1)
        .on_complete([&ok](std::string, unsigned status) {
            if (status >= 200 && status < 300) {
                ok = true;
            }
        })
        .on_error([](std::string, std::string, unsigned) {})
        .perform_sync();
    return ok;
}

void Engine::start_async()
{
    bool expected = false;
    if (!m_starting.compare_exchange_strong(expected, true)) {
        return;
    }
    std::thread([this]() {
        ensure_running_blocking(25000);
        m_starting.store(false, std::memory_order_release);
    }).detach();
}

bool Engine::is_child_alive_locked() const
{
#ifdef _WIN32
    if (m_process_handle == nullptr) {
        return false;
    }
    DWORD code = 0;
    if (!GetExitCodeProcess(static_cast<HANDLE>(m_process_handle), &code)) {
        return false;
    }
    return code == STILL_ACTIVE;
#else
    if (m_child_pid <= 0) {
        return false;
    }
    int status = 0;
    pid_t res = waitpid(static_cast<pid_t>(m_child_pid), &status, WNOHANG);
    return res == 0;
#endif
}

void Engine::terminate_child_locked()
{
#ifdef _WIN32
    if (m_process_handle != nullptr) {
        TerminateProcess(static_cast<HANDLE>(m_process_handle), 0);
        WaitForSingleObject(static_cast<HANDLE>(m_process_handle), 2000);
        CloseHandle(static_cast<HANDLE>(m_process_handle));
        m_process_handle = nullptr;
    }
    if (m_job_handle != nullptr) {
        CloseHandle(static_cast<HANDLE>(m_job_handle));
        m_job_handle = nullptr;
    }
#else
    if (m_child_pid > 0) {
        pid_t pid = static_cast<pid_t>(m_child_pid);
        kill(pid, SIGTERM);
        int status = 0;
        for (int i = 0; i < 20; ++i) {
            if (waitpid(pid, &status, WNOHANG) != 0) {
                break;
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(50));
        }
        kill(pid, SIGKILL);
        waitpid(pid, &status, WNOHANG);
        m_child_pid = -1;
    }
#endif
}

bool Engine::ensure_running_blocking(int timeout_ms)
{
    if (check_health_once(1)) {
        m_ready.store(true, std::memory_order_release);
        return true;
    }

    const BridgeConfig cfg = config();
    if (cfg.use_remote) {
        m_ready.store(false, std::memory_order_release);
        std::lock_guard<std::mutex> lock(m_proc_mutex);
        m_last_error = "Remote OrcaPod server unreachable at " + cfg.remote_url;
        return false;
    }

    {
        std::lock_guard<std::mutex> lock(m_proc_mutex);
        if (!is_child_alive_locked()) {
            terminate_child_locked();

            const fs::path server_bin = find_server_binary();
            if (server_bin.empty()) {
                m_last_error = "Bundled orcapod-server executable not found inside resources/orcapod-engine.";
                BOOST_LOG_TRIVIAL(error) << "OrcaPod: " << m_last_error;
                m_ready.store(false, std::memory_order_release);
                return false;
            }

            const fs::path data_dir = engine_data_dir();
            boost::system::error_code ec;
            fs::create_directories(data_dir, ec);

            const std::string slicer_bin = find_slicer_binary();
            const std::string data_dir_str = data_dir.string();
            const std::string profiles_dir_str = (fs::path(Slic3r::resources_dir()) / "profiles").string();
            const std::string output_dir_str = active_sliced_output_dir();
            const std::string workers_str = std::to_string(std::max(1, std::min(4, cfg.slicer_workers)));
            if (!output_dir_str.empty()) {
                fs::create_directories(output_dir_str, ec);
            }

            BOOST_LOG_TRIVIAL(info)
                << "OrcaPod: starting embedded engine " << server_bin.string()
                << " on 127.0.0.1:" << cfg.embedded_port
                << " (ORCAPOD_ORCASLICER_BIN=" << slicer_bin
                << ", ORCAPOD_SLICED_OUTPUT_DIR=" << output_dir_str
                << ", workers=" << workers_str << ")";

#ifdef _WIN32
            SetEnvironmentVariableW(L"ORCAPOD_DATA_DIR", utf8_to_wide(data_dir_str).c_str());
            if (!slicer_bin.empty()) {
                SetEnvironmentVariableW(L"ORCAPOD_ORCASLICER_BIN", utf8_to_wide(slicer_bin).c_str());
            }
            if (!profiles_dir_str.empty() && fs::is_directory(profiles_dir_str)) {
                SetEnvironmentVariableW(L"ORCAPOD_PROFILES_DIR", utf8_to_wide(profiles_dir_str).c_str());
            }
            if (!output_dir_str.empty()) {
                SetEnvironmentVariableW(L"ORCAPOD_SLICED_OUTPUT_DIR", utf8_to_wide(output_dir_str).c_str());
            }
            SetEnvironmentVariableW(L"ORCAPOD_SLICER_MAX_WORKERS", utf8_to_wide(workers_str).c_str());

            if (m_job_handle == nullptr) {
                HANDLE job = CreateJobObjectW(nullptr, nullptr);
                if (job != nullptr) {
                    JOBOBJECT_EXTENDED_LIMIT_INFORMATION jeli{};
                    jeli.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
                    SetInformationJobObject(job, JobObjectExtendedLimitInformation, &jeli, sizeof(jeli));
                    m_job_handle = job;
                }
            }

            std::wstring exe_w = utf8_to_wide(server_bin.string());
            std::wstring work_w = utf8_to_wide(data_dir_str);
            std::wstring cmd_w = L"\"" + exe_w + L"\" --no-browser --host 127.0.0.1 --port "
                + std::to_wstring(cfg.embedded_port);

            STARTUPINFOW si{};
            si.cb = sizeof(si);
            PROCESS_INFORMATION pi{};
            if (!CreateProcessW(
                    exe_w.c_str(),
                    &cmd_w[0],
                    nullptr,
                    nullptr,
                    FALSE,
                    CREATE_NO_WINDOW,
                    nullptr,
                    work_w.c_str(),
                    &si,
                    &pi)) {
                m_last_error = "Failed to spawn orcapod-server.exe (Win32 error " + std::to_string(GetLastError()) + ")";
                BOOST_LOG_TRIVIAL(error) << "OrcaPod: " << m_last_error;
                m_ready.store(false, std::memory_order_release);
                return false;
            }
            CloseHandle(pi.hThread);
            if (m_job_handle != nullptr) {
                AssignProcessToJobObject(static_cast<HANDLE>(m_job_handle), pi.hProcess);
            }
            m_process_handle = pi.hProcess;
#else
            const std::string port_str = std::to_string(cfg.embedded_port);
            const std::string exe_str = server_bin.string();
            const std::string log_str = (data_dir / "orcapod-engine.log").string();
            pid_t pid = fork();
            if (pid == 0) {
#ifdef __linux__
                prctl(PR_SET_PDEATHSIG, SIGTERM);
#endif
                setenv("ORCAPOD_DATA_DIR", data_dir_str.c_str(), 1);
                if (!slicer_bin.empty()) {
                    setenv("ORCAPOD_ORCASLICER_BIN", slicer_bin.c_str(), 1);
                }
                if (!profiles_dir_str.empty() && fs::is_directory(profiles_dir_str)) {
                    setenv("ORCAPOD_PROFILES_DIR", profiles_dir_str.c_str(), 1);
                }
                if (!output_dir_str.empty()) {
                    setenv("ORCAPOD_SLICED_OUTPUT_DIR", output_dir_str.c_str(), 1);
                }
                setenv("ORCAPOD_SLICER_MAX_WORKERS", workers_str.c_str(), 1);
                if (chdir(data_dir_str.c_str()) != 0) {}
                int fd = open(log_str.c_str(), O_WRONLY | O_CREAT | O_APPEND, 0644);
                if (fd >= 0) {
                    dup2(fd, STDOUT_FILENO);
                    dup2(fd, STDERR_FILENO);
                    close(fd);
                }
                execl(
                    exe_str.c_str(),
                    exe_str.c_str(),
                    "--no-browser",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    port_str.c_str(),
                    static_cast<char*>(nullptr));
                _exit(127);
            } else if (pid < 0) {
                m_last_error = "Failed to fork embedded orcapod-server process.";
                BOOST_LOG_TRIVIAL(error) << "OrcaPod: " << m_last_error;
                m_ready.store(false, std::memory_order_release);
                return false;
            }
            m_child_pid = static_cast<long long>(pid);
#endif
            m_last_error.clear();
        }
    }

    const int attempts = std::max(1, timeout_ms / 250);
    for (int i = 0; i < attempts; ++i) {
        if (check_health_once(1)) {
            m_ready.store(true, std::memory_order_release);
            return true;
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(250));
    }

    m_ready.store(false, std::memory_order_release);
    std::lock_guard<std::mutex> lock(m_proc_mutex);
    m_last_error = "Timed out waiting for embedded OrcaPod Farm Engine health endpoint.";
    return false;
}

void Engine::stop()
{
    m_ready.store(false, std::memory_order_release);
    std::lock_guard<std::mutex> lock(m_proc_mutex);
    terminate_child_locked();
}

void Engine::ingest_plate_async(
    const fs::path& threemf_path,
    const std::string& project_name,
    bool auto_slice,
    std::function<void(const IngestResult&)> on_complete)
{
    std::thread([this, threemf_path, project_name, auto_slice, on_complete]() {
        IngestResult result;
        if (!ensure_running_blocking(25000)) {
            boost::system::error_code ec;
            fs::remove(threemf_path, ec);
            result.ok = false;
            result.error_message = last_error();
            if (result.error_message.empty()) {
                result.error_message = "OrcaPod Farm Engine is not reachable.";
            }
            if (on_complete) {
                on_complete(result);
            }
            return;
        }

        const BridgeConfig cfg = config();
        const std::string endpoint = active_base_url() + "/api/ingest/orcaslicer";
        const std::string filename = threemf_path.filename().string();

        Http::post(endpoint)
            .timeout_connect(10)
            .timeout_max(180)
            .form_add("name", project_name)
            .form_add("auto_slice", auto_slice ? "true" : "false")
            .form_add("preserve_all_settings", "true")
            .form_add("require_loaded_filament", cfg.require_loaded_filament ? "true" : "false")
            .form_add_file("file", threemf_path, filename)
            .on_complete([&result](std::string body, unsigned status) {
                result.http_status = static_cast<int>(status);
                result.response_body = std::move(body);
                result.ok = (status >= 200 && status < 300);
                if (!result.ok) {
                    result.error_message = "HTTP " + std::to_string(status);
                }
            })
            .on_error([&result](std::string body, std::string err, unsigned status) {
                result.ok = false;
                result.http_status = static_cast<int>(status);
                result.response_body = std::move(body);
                result.error_message = err.empty() ? ("HTTP " + std::to_string(status)) : std::move(err);
            })
            .perform_sync();

        boost::system::error_code ec;
        fs::remove(threemf_path, ec);

        if (on_complete) {
            on_complete(result);
        }
    }).detach();
}

} // namespace OrcaPod
} // namespace Slic3r
