#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <string.h>

typedef struct {
    int kind;
    const void *data;
    Py_ssize_t length;
} UnicodeView;

static Py_UCS4 char_at(const UnicodeView *view, Py_ssize_t index) {
    return PyUnicode_READ(view->kind, view->data, index);
}

static int starts_with(const UnicodeView *view, Py_ssize_t index, const char *needle) {
    size_t length = strlen(needle);
    if (index < 0 || index > view->length || length > (size_t)(view->length - index))
        return 0;
    for (size_t i = 0; i < length; ++i)
        if (char_at(view, index + (Py_ssize_t)i) != (unsigned char)needle[i])
            return 0;
    return 1;
}

static Py_ssize_t find_char(const UnicodeView *view, Py_ssize_t index, unsigned char value) {
    if (index >= view->length) return view->length;
    if (view->kind == PyUnicode_1BYTE_KIND) {
        const unsigned char *base = view->data;
        const unsigned char *found = memchr(base + index, value, (size_t)(view->length - index));
        return found ? (Py_ssize_t)(found - base) : view->length;
    }
    for (; index < view->length; ++index)
        if (char_at(view, index) == value) return index;
    return view->length;
}

static Py_ssize_t find_sequence(const UnicodeView *view, Py_ssize_t index, const char *value) {
    while ((index = find_char(view, index, (unsigned char)value[0])) < view->length) {
        if (starts_with(view, index, value)) return index;
        ++index;
    }
    return view->length;
}

static Py_ssize_t tag_end(const UnicodeView *view, Py_ssize_t index) {
    Py_UCS4 quote = 0;
    for (++index; index < view->length; ++index) {
        Py_UCS4 ch = char_at(view, index);
        if (quote) {
            if (ch == quote) quote = 0;
        } else if (ch == '\'' || ch == '"') quote = ch;
        else if (ch == '>') return index;
    }
    return view->length;
}

static int self_closing(const UnicodeView *view, Py_ssize_t start, Py_ssize_t end) {
    while (end > start + 1) {
        Py_UCS4 ch = char_at(view, end - 1);
        if (ch != ' ' && ch != '\t' && ch != '\r' && ch != '\n') break;
        --end;
    }
    return end > start && char_at(view, end - 1) == '/';
}

static PyObject *fail(const char *message) {
    PyErr_SetString(PyExc_ValueError, message);
    return NULL;
}

/* Returns the next complete child span or None at the closing w:body tag. */
static PyObject *next_child(PyObject *self, PyObject *args) {
    PyObject *text;
    Py_ssize_t pos, start = -1, depth = 0;
    (void)self;
    if (!PyArg_ParseTuple(args, "Un:next_child", &text, &pos)) return NULL;
    UnicodeView view = {PyUnicode_KIND(text), PyUnicode_DATA(text), PyUnicode_GET_LENGTH(text)};
    if (pos < 0 || pos > view.length) return fail("invalid scanner position");
    while (pos < view.length) {
        Py_ssize_t lt = find_char(&view, pos, '<');
        Py_ssize_t gt;
        if (lt == view.length) return fail("unclosed w:body");
        if (starts_with(&view, lt, "<!--")) {
            pos = find_sequence(&view, lt + 4, "-->");
            if (pos == view.length) return fail("unclosed comment in w:body");
            pos += 3;
            continue;
        }
        if (starts_with(&view, lt, "<![CDATA[")) {
            pos = find_sequence(&view, lt + 9, "]]>");
            if (pos == view.length) return fail("unclosed CDATA in w:body");
            pos += 3;
            continue;
        }
        if (starts_with(&view, lt, "<?")) {
            pos = find_sequence(&view, lt + 2, "?>");
            if (pos == view.length) return fail("unclosed processing instruction in w:body");
            pos += 2;
            continue;
        }
        gt = tag_end(&view, lt);
        if (gt == view.length) return fail("unclosed tag in w:body");
        if (starts_with(&view, lt, "</")) {
            if (depth > 0) {
                if (--depth == 0) return Py_BuildValue("(nn)", start, gt + 1);
            } else {
                Py_ssize_t end = lt + 2;
                while (end < view.length) {
                    Py_UCS4 ch = char_at(&view, end);
                    if (ch == ' ' || ch == '\t' || ch == '\r' || ch == '\n' || ch == '/' || ch == '>') break;
                    ++end;
                }
                if (end - lt - 2 == 6 && starts_with(&view, lt + 2, "w:body")) Py_RETURN_NONE;
                return fail("unexpected closing tag in w:body");
            }
        } else if (!starts_with(&view, lt, "<!")) {
            if (depth == 0) {
                start = lt;
                if (self_closing(&view, lt, gt)) return Py_BuildValue("(nn)", lt, gt + 1);
                depth = 1;
            } else if (!self_closing(&view, lt, gt)) {
                if (depth == PY_SSIZE_T_MAX) return fail("body nesting too deep");
                ++depth;
            }
        }
        pos = gt + 1;
    }
    return fail("unclosed w:body");
}

static PyMethodDef methods[] = {
    {"next_child", next_child, METH_VARARGS, "Find the next raw body child."},
    {NULL, NULL, 0, NULL}
};

static struct PyModuleDef module = {
    PyModuleDef_HEAD_INIT, "_body_scanner", NULL, -1, methods, NULL, NULL, NULL, NULL
};

PyMODINIT_FUNC PyInit__body_scanner(void) { return PyModule_Create(&module); }
