#include "OrcaPodFarmPanel.hpp"

#include "slic3r/GUI/GUI_App.hpp"
#include "slic3r/GUI/MainFrame.hpp"
#include "slic3r/GUI/Widgets/WebView.hpp"
#include "slic3r/Utils/OrcaPodEngine.hpp"

#include <boost/filesystem/operations.hpp>
#include <wx/button.h>
#include <wx/checkbox.h>
#include <wx/dialog.h>
#include <wx/dirdlg.h>
#include <wx/msgdlg.h>
#include <wx/radiobut.h>
#include <wx/sizer.h>
#include <wx/spinctrl.h>
#include <wx/stattext.h>
#include <wx/textctrl.h>
#include <wx/utils.h>
#include <wx/webview.h>

namespace Slic3r {
namespace GUI {

OrcaPodFarmPanel::OrcaPodFarmPanel(wxWindow* parent)
    : wxPanel(parent, wxID_ANY, wxDefaultPosition, wxDefaultSize)
    , m_poll_timer(this)
{
    auto* root_sizer = new wxBoxSizer(wxVERTICAL);

    auto* toolbar = new wxPanel(this, wxID_ANY);
    toolbar->SetBackgroundColour(wxColour(20, 20, 24));
    auto* tb_sizer = new wxBoxSizer(wxHORIZONTAL);

    m_status_text = new wxStaticText(
        toolbar,
        wxID_ANY,
        wxString::FromUTF8("OrcaPod Farm Engine: starting..."));
    m_status_text->SetForegroundColour(wxColour(244, 244, 245));

    m_auto_slice_chk = new wxCheckBox(
        toolbar,
        wxID_ANY,
        wxString::FromUTF8("Auto-slice farm on Slice plate"));
    m_auto_slice_chk->SetForegroundColour(wxColour(244, 244, 245));
    m_auto_slice_chk->SetValue(Slic3r::OrcaPod::Engine::instance().config().auto_farm_on_slice);

    m_slice_stage_btn = new wxButton(toolbar, wxID_ANY, wxString::FromUTF8("Farm Slice & Stage Plate"));
    m_reload_btn = new wxButton(toolbar, wxID_ANY, wxString::FromUTF8("Reload"));
    m_folder_btn = new wxButton(toolbar, wxID_ANY, wxString::FromUTF8("Open Output Folder"));
    m_browser_btn = new wxButton(toolbar, wxID_ANY, wxString::FromUTF8("Open in Browser"));
    m_conn_btn = new wxButton(toolbar, wxID_ANY, wxString::FromUTF8("Farm Connection..."));

    tb_sizer->Add(m_status_text, 1, wxALIGN_CENTER_VERTICAL | wxLEFT | wxRIGHT, 10);
    tb_sizer->Add(m_auto_slice_chk, 0, wxALIGN_CENTER_VERTICAL | wxRIGHT, 8);
    tb_sizer->Add(m_slice_stage_btn, 0, wxALIGN_CENTER_VERTICAL | wxALL, 5);
    tb_sizer->Add(m_reload_btn, 0, wxALIGN_CENTER_VERTICAL | wxTOP | wxBOTTOM | wxRIGHT, 5);
    tb_sizer->Add(m_folder_btn, 0, wxALIGN_CENTER_VERTICAL | wxTOP | wxBOTTOM | wxRIGHT, 5);
    tb_sizer->Add(m_browser_btn, 0, wxALIGN_CENTER_VERTICAL | wxTOP | wxBOTTOM | wxRIGHT, 5);
    tb_sizer->Add(m_conn_btn, 0, wxALIGN_CENTER_VERTICAL | wxTOP | wxBOTTOM | wxRIGHT, 8);
    toolbar->SetSizer(tb_sizer);

    m_browser = WebView::CreateWebView(this, wxEmptyString);
    if (m_browser != nullptr) {
        m_browser->Bind(wxEVT_WEBVIEW_LOADED, &OrcaPodFarmPanel::on_webview_loaded, this);
        m_browser->Bind(wxEVT_WEBVIEW_NEWWINDOW, &OrcaPodFarmPanel::on_webview_newwindow, this);
    }

    auto* accent_divider = new wxPanel(this, wxID_ANY, wxDefaultPosition, wxSize(-1, 2));
    accent_divider->SetBackgroundColour(wxColour(124, 58, 237));

    root_sizer->Add(toolbar, 0, wxEXPAND);
    root_sizer->Add(accent_divider, 0, wxEXPAND);
    if (m_browser != nullptr) {
        root_sizer->Add(m_browser, 1, wxEXPAND);
    }
    SetSizer(root_sizer);

    m_auto_slice_chk->Bind(wxEVT_CHECKBOX, [this](wxCommandEvent&) {
        auto& eng = Slic3r::OrcaPod::Engine::instance();
        Slic3r::OrcaPod::BridgeConfig cfg = eng.config();
        cfg.auto_farm_on_slice = m_auto_slice_chk->GetValue();
        eng.save_config(cfg);
    });

    m_slice_stage_btn->Bind(wxEVT_BUTTON, [](wxCommandEvent&) {
        if (wxGetApp().mainframe != nullptr) {
            wxGetApp().mainframe->send_current_plate_to_orcapod_farm(true, true);
        }
    });

    m_reload_btn->Bind(wxEVT_BUTTON, [this](wxCommandEvent&) {
        reload_farm_view();
    });

    m_folder_btn->Bind(wxEVT_BUTTON, [](wxCommandEvent&) {
        const std::string out_dir = Slic3r::OrcaPod::Engine::instance().active_sliced_output_dir();
        if (!out_dir.empty()) {
            boost::system::error_code ec;
            boost::filesystem::create_directories(out_dir, ec);
            wxLaunchDefaultApplication(wxString::FromUTF8(out_dir));
        }
    });

    m_browser_btn->Bind(wxEVT_BUTTON, [](wxCommandEvent&) {
        const std::string url = Slic3r::OrcaPod::Engine::instance().active_base_url();
        wxLaunchDefaultBrowser(wxString::FromUTF8(url));
    });

    m_conn_btn->Bind(wxEVT_BUTTON, &OrcaPodFarmPanel::on_open_connection_dialog, this);
    Bind(wxEVT_TIMER, &OrcaPodFarmPanel::on_poll_timer, this, m_poll_timer.GetId());

    Slic3r::OrcaPod::Engine::instance().start_async();
    load_farm_url_if_ready();
}

OrcaPodFarmPanel::~OrcaPodFarmPanel()
{
    m_poll_timer.Stop();
    if (m_browser != nullptr) {
        m_browser->Destroy();
        m_browser = nullptr;
    }
}

bool OrcaPodFarmPanel::Show(bool show)
{
    bool res = wxPanel::Show(show);
    if (show) {
        load_farm_url_if_ready();
        refresh_farm_data();
    }
    return res;
}

void OrcaPodFarmPanel::refresh_farm_data()
{
    if (m_browser != nullptr && m_url_loaded) {
        WebView::RunScript(
            m_browser,
            wxString::FromUTF8("if (window.__orcapodRefreshFarm) { window.__orcapodRefreshFarm(); }"));
    }
}

void OrcaPodFarmPanel::set_banner_status(const std::string& text)
{
    if (m_status_text != nullptr) {
        m_status_text->SetLabel(wxString::FromUTF8(text));
        Layout();
    }
}

void OrcaPodFarmPanel::navigate_to_tab(const std::string& tab_slug)
{
    m_pending_tab = tab_slug.empty() ? std::string("matrix") : tab_slug;
    if (m_browser != nullptr && m_url_loaded) {
        const wxString js = wxString::Format(
            "if (window.__orcapodSelectTab) { window.__orcapodSelectTab('%s'); } "
            "else { window.location.hash = '#%s'; }",
            wxString::FromUTF8(m_pending_tab),
            wxString::FromUTF8(m_pending_tab));
        WebView::RunScript(m_browser, js);
        return;
    }
    load_farm_url_if_ready();
}

void OrcaPodFarmPanel::reload_farm_view()
{
    const std::string base = Slic3r::OrcaPod::Engine::instance().active_base_url();
    if (base != m_loaded_base_url) {
        m_url_loaded = false;
    }
    Slic3r::OrcaPod::Engine::instance().start_async();
    if (m_url_loaded && m_browser != nullptr) {
        m_browser->Reload();
    } else {
        load_farm_url_if_ready();
    }
}

void OrcaPodFarmPanel::load_farm_url_if_ready()
{
    auto& eng = Slic3r::OrcaPod::Engine::instance();
    if (eng.is_ready() || eng.check_health_once(1)) {
        m_poll_timer.Stop();
        const std::string base = eng.active_base_url();
        const std::string target = base + "/#" + m_pending_tab;
        set_banner_status("OrcaPod Farm connected (" + base + ")");
        if (m_browser != nullptr && (!m_url_loaded || m_loaded_base_url != base)) {
            m_loaded_base_url = base;
            m_url_loaded = false;
            m_browser->LoadURL(wxString::FromUTF8(target));
        }
        return;
    }

    const std::string err = eng.last_error();
    if (!err.empty()) {
        set_banner_status("OrcaPod Engine: " + err);
    } else {
        set_banner_status("OrcaPod Farm Engine: starting local backend...");
    }
    if (!m_poll_timer.IsRunning()) {
        m_poll_timer.Start(350);
    }
}

void OrcaPodFarmPanel::on_poll_timer(wxTimerEvent&)
{
    load_farm_url_if_ready();
}

void OrcaPodFarmPanel::on_webview_loaded(wxWebViewEvent& evt)
{
    const wxString url = evt.GetURL();
    if (url.IsEmpty() || url == "about:blank") {
        return;
    }
    m_url_loaded = true;
}

void OrcaPodFarmPanel::on_webview_newwindow(wxWebViewEvent& evt)
{
    const wxString url = evt.GetURL();
    if (!url.IsEmpty()) {
        wxLaunchDefaultBrowser(url);
    }
    evt.Veto();
}

void OrcaPodFarmPanel::on_open_connection_dialog(wxCommandEvent&)
{
    auto& eng = Slic3r::OrcaPod::Engine::instance();
    Slic3r::OrcaPod::BridgeConfig cfg = eng.config();

    const Slic3r::OrcaPod::BridgeConfig prev_cfg = cfg;
    wxDialog dlg(
        this,
        wxID_ANY,
        wxString::FromUTF8("OrcaPod Farm Connection & Output Settings"),
        wxDefaultPosition,
        wxSize(540, 390));
    auto* sizer = new wxBoxSizer(wxVERTICAL);

    auto* local_radio = new wxRadioButton(
        &dlg,
        wxID_ANY,
        wxString::FromUTF8("Embedded Local Engine (auto-starts inside OrcaPod Slicer)"),
        wxDefaultPosition,
        wxDefaultSize,
        wxRB_GROUP);
    auto* remote_radio = new wxRadioButton(
        &dlg,
        wxID_ANY,
        wxString::FromUTF8("Remote Linux Shop Server URL:"));

    local_radio->SetValue(!cfg.use_remote);
    remote_radio->SetValue(cfg.use_remote);

    auto* url_ctrl = new wxTextCtrl(
        &dlg,
        wxID_ANY,
        wxString::FromUTF8(cfg.remote_url),
        wxDefaultPosition,
        wxSize(480, -1));
    url_ctrl->Enable(cfg.use_remote);

    auto* out_label = new wxStaticText(
        &dlg,
        wxID_ANY,
        wxString::FromUTF8("Sliced Output Folder (creates subfolders per printer model):"));
    auto* out_row = new wxBoxSizer(wxHORIZONTAL);
    auto* out_ctrl = new wxTextCtrl(
        &dlg,
        wxID_ANY,
        wxString::FromUTF8(cfg.sliced_output_dir),
        wxDefaultPosition,
        wxSize(380, -1));
    auto* browse_btn = new wxButton(&dlg, wxID_ANY, wxString::FromUTF8("Browse..."));
    browse_btn->Bind(wxEVT_BUTTON, [&dlg, out_ctrl](wxCommandEvent&) {
        wxDirDialog dir_dlg(
            &dlg,
            wxString::FromUTF8("Select Sliced Output Folder"),
            out_ctrl->GetValue());
        if (dir_dlg.ShowModal() == wxID_OK) {
            out_ctrl->SetValue(dir_dlg.GetPath());
        }
    });
    out_row->Add(out_ctrl, 1, wxEXPAND | wxRIGHT, 6);
    out_row->Add(browse_btn, 0, wxALIGN_CENTER_VERTICAL);

    auto* workers_row = new wxBoxSizer(wxHORIZONTAL);
    auto* workers_label = new wxStaticText(
        &dlg,
        wxID_ANY,
        wxString::FromUTF8("Parallel Slice Workers (1 = sequential, 2-4 = faster):"));
    auto* workers_spin = new wxSpinCtrl(
        &dlg,
        wxID_ANY,
        wxString::Format("%d", cfg.slicer_workers),
        wxDefaultPosition,
        wxSize(70, -1),
        wxSP_ARROW_KEYS,
        1,
        4,
        cfg.slicer_workers);
    workers_row->Add(workers_label, 1, wxALIGN_CENTER_VERTICAL | wxRIGHT, 8);
    workers_row->Add(workers_spin, 0, wxALIGN_CENTER_VERTICAL);

    auto* auto_farm_chk = new wxCheckBox(
        &dlg,
        wxID_ANY,
        wxString::FromUTF8("Automatically slice matching farm printers when clicking Slice plate"));
    auto_farm_chk->SetValue(cfg.auto_farm_on_slice);

    auto* loaded_chk = new wxCheckBox(
        &dlg,
        wxID_ANY,
        wxString::FromUTF8("Require matching filament already loaded in Matrix"));
    loaded_chk->SetValue(cfg.require_loaded_filament);

    local_radio->Bind(wxEVT_RADIOBUTTON, [url_ctrl](wxCommandEvent&) { url_ctrl->Enable(false); });
    remote_radio->Bind(wxEVT_RADIOBUTTON, [url_ctrl](wxCommandEvent&) { url_ctrl->Enable(true); });

    sizer->Add(local_radio, 0, wxALL, 10);
    sizer->Add(remote_radio, 0, wxLEFT | wxRIGHT, 10);
    sizer->Add(url_ctrl, 0, wxEXPAND | wxLEFT | wxRIGHT | wxTOP, 8);
    sizer->Add(out_label, 0, wxLEFT | wxRIGHT | wxTOP, 10);
    sizer->Add(out_row, 0, wxEXPAND | wxLEFT | wxRIGHT | wxTOP, 6);
    sizer->Add(workers_row, 0, wxEXPAND | wxLEFT | wxRIGHT | wxTOP, 10);
    sizer->Add(auto_farm_chk, 0, wxLEFT | wxRIGHT | wxTOP, 10);
    sizer->Add(loaded_chk, 0, wxALL, 10);
    sizer->AddStretchSpacer(1);
    sizer->Add(dlg.CreateButtonSizer(wxOK | wxCANCEL), 0, wxALIGN_RIGHT | wxALL, 10);

    dlg.SetSizer(sizer);
    dlg.Layout();

    if (dlg.ShowModal() == wxID_OK) {
        cfg.use_remote = remote_radio->GetValue();
        cfg.remote_url = std::string(url_ctrl->GetValue().ToUTF8().data());
        cfg.sliced_output_dir = std::string(out_ctrl->GetValue().ToUTF8().data());
        cfg.slicer_workers = workers_spin->GetValue();
        cfg.auto_farm_on_slice = auto_farm_chk->GetValue();
        cfg.require_loaded_filament = loaded_chk->GetValue();
        eng.save_config(cfg);
        if (m_auto_slice_chk != nullptr) {
            m_auto_slice_chk->SetValue(cfg.auto_farm_on_slice);
        }
        const bool engine_env_changed =
            (prev_cfg.use_remote != cfg.use_remote)
            || (prev_cfg.sliced_output_dir != cfg.sliced_output_dir)
            || (prev_cfg.slicer_workers != cfg.slicer_workers);
        if (engine_env_changed && !cfg.use_remote) {
            eng.stop();
        }
        m_url_loaded = false;
        m_loaded_base_url.clear();
        eng.start_async();
        load_farm_url_if_ready();
    }
}

} // namespace GUI
} // namespace Slic3r
