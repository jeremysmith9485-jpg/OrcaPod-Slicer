#pragma once

#include "Lazy.hpp"

#include <wx/panel.h>
#include <wx/timer.h>

#include <string>

class wxButton;
class wxCheckBox;
class wxStaticText;
class wxWebView;
class wxWebViewEvent;

namespace Slic3r {
namespace GUI {

class OrcaPodFarmPanel : public wxPanel, public LazyInstance<OrcaPodFarmPanel>
{
public:
    explicit OrcaPodFarmPanel(wxWindow* parent);
    ~OrcaPodFarmPanel() override;

    bool Show(bool show = true) override;

    void set_banner_status(const std::string& text);
    void navigate_to_tab(const std::string& tab_slug);
    void refresh_farm_data();
    void reload_farm_view();

private:
    void on_poll_timer(wxTimerEvent& evt);
    void on_webview_loaded(wxWebViewEvent& evt);
    void on_webview_newwindow(wxWebViewEvent& evt);
    void on_open_connection_dialog(wxCommandEvent& evt);
    void load_farm_url_if_ready();

    wxStaticText* m_status_text{ nullptr };
    wxCheckBox*   m_auto_slice_chk{ nullptr };
    wxButton*     m_slice_stage_btn{ nullptr };
    wxButton*     m_reload_btn{ nullptr };
    wxButton*     m_folder_btn{ nullptr };
    wxButton*     m_browser_btn{ nullptr };
    wxButton*     m_conn_btn{ nullptr };
    wxWebView*    m_browser{ nullptr };
    wxTimer       m_poll_timer;

    std::string   m_pending_tab{ "matrix" };
    bool          m_url_loaded{ false };
    std::string   m_loaded_base_url;
};

} // namespace GUI
} // namespace Slic3r
