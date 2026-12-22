#include <Python.h>
#include <android/log.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

#define SW_TAG "SolidWritingNative"
#define SW_LOGI(...) __android_log_print(ANDROID_LOG_INFO, SW_TAG, __VA_ARGS__)
#define SW_LOGE(...) __android_log_print(ANDROID_LOG_ERROR, SW_TAG, __VA_ARGS__)

namespace {

std::string env_or_empty(const char* name) {
    const char* val = std::getenv(name);
    return val ? std::string(val) : std::string();
}

void split_and_append_paths(PyConfig* config, const std::string& paths) {
    if (paths.empty()) {
        return;
    }
    std::size_t start = 0;
    while (start <= paths.size()) {
        std::size_t pos = paths.find(':', start);
        if (pos == std::string::npos) {
            pos = paths.size();
        }
        std::string item = paths.substr(start, pos - start);
        if (!item.empty()) {
            wchar_t* witem = Py_DecodeLocale(item.c_str(), nullptr);
            if (witem) {
                PyWideStringList_Append(&config->module_search_paths, witem);
                PyMem_RawFree(witem);
            }
        }
        start = pos + 1;
    }
}

}  // namespace

#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wmain"
extern "C" int main(int argc, char* argv[]) {
#pragma clang diagnostic pop
    (void)argc;
    (void)argv;

    const std::string bundle_dir = env_or_empty("SOLIDWRITING_BUNDLE_DIR");
    const std::string python_home = env_or_empty("PYTHONHOME");
    const std::string python_path = env_or_empty("PYTHONPATH");
    const std::string bootstrap_path = bundle_dir + "/bootstrap_android.py";

    SW_LOGI("Starting SolidWriting Python 3.14 bootstrap (bundle=%s, pythonpath=%s)",
            bundle_dir.c_str(), python_path.c_str());

    PyPreConfig preconfig;
    PyPreConfig_InitPythonConfig(&preconfig);
    preconfig.utf8_mode = 1;
    PyStatus status = Py_PreInitialize(&preconfig);
    if (PyStatus_Exception(status)) {
        SW_LOGE("Py_PreInitialize failed: %s", status.err_msg ? status.err_msg : "unknown");
        return 1;
    }

    PyConfig config;
    PyConfig_InitPythonConfig(&config);
    config.parse_argv = 0;
    config.use_environment = 1;
    config.write_bytecode = 1;
    config.install_signal_handlers = 0;

    if (!python_home.empty()) {
        status = PyConfig_SetBytesString(&config, &config.home, python_home.c_str());
        if (PyStatus_Exception(status)) {
            SW_LOGE("PyConfig_SetBytesString(home) failed: %s",
                    status.err_msg ? status.err_msg : "unknown");
            PyConfig_Clear(&config);
            return 1;
        }
    }

    if (!python_path.empty()) {
        config.module_search_paths_set = 1;
        split_and_append_paths(&config, python_path);
    }

    const wchar_t* py_argv[] = {L"solidwriting"};
    status = PyConfig_SetArgv(&config, 1, const_cast<wchar_t**>(py_argv));
    if (PyStatus_Exception(status)) {
        SW_LOGE("PyConfig_SetArgv failed: %s", status.err_msg ? status.err_msg : "unknown");
        PyConfig_Clear(&config);
        return 1;
    }

    status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(status)) {
        SW_LOGE("Py_InitializeFromConfig failed: %s",
                status.err_msg ? status.err_msg : "unknown");
        return 1;
    }

    FILE* fp = std::fopen(bootstrap_path.c_str(), "rb");
    if (!fp) {
        SW_LOGE("Unable to open bootstrap script: %s", bootstrap_path.c_str());
        Py_FinalizeEx();
        return 1;
    }

    SW_LOGI("Executing %s", bootstrap_path.c_str());
    const int rc = PyRun_SimpleFileEx(fp, bootstrap_path.c_str(), 1);
    if (rc != 0) {
        SW_LOGE("SolidWriting bootstrap exited with error code %d", rc);
    } else {
        SW_LOGI("SolidWriting bootstrap finished cleanly");
    }

    Py_FinalizeEx();
    return rc == 0 ? 0 : 1;
}
