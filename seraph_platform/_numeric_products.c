/* Isolated experiment: C product iterator consumed by unchanged math.fsum. */
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <string.h>
#include <math.h>
#include <float.h>
#if DBL_MANT_DIG != 53 || DBL_MAX_EXP != 1024
#error Binary64 arithmetic is required
#endif

typedef struct {
    PyObject_HEAD
    PyObject *left, *right;
    Py_buffer buffer;
    Py_ssize_t position, size;
} Products;

static void release(Products *self) {
    if (self->buffer.obj) PyBuffer_Release(&self->buffer);
    Py_XDECREF(self->left); Py_XDECREF(self->right);
    Py_TYPE(self)->tp_free((PyObject *)self);
}
static PyObject *next_product(Products *self) {
    if (self->position >= self->size) return NULL;
    Py_ssize_t i = self->position++;
    double x = PyFloat_AsDouble(PySequence_Fast_GET_ITEM(self->left, i));
    if (PyErr_Occurred()) return NULL;
    double y;
    if (self->buffer.obj) memcpy(&y, (char *)self->buffer.buf + i*sizeof(double), sizeof(double));
    else y = PyFloat_AsDouble(PySequence_Fast_GET_ITEM(self->right, i));
    if (PyErr_Occurred()) return NULL;
    volatile double product = x*y;
    return PyFloat_FromDouble(product);
}
static PyTypeObject ProductsType = {
    PyVarObject_HEAD_INIT(NULL, 0)
    .tp_name = "_numeric_products.Products",
    .tp_basicsize = sizeof(Products),
    .tp_flags = Py_TPFLAGS_DEFAULT,
    .tp_dealloc = (destructor)release,
    .tp_iter = PyObject_SelfIter,
    .tp_iternext = (iternextfunc)next_product,
};
static PyObject *dot(PyObject *self, PyObject *args) {
    (void)self;
    PyObject *left, *right, *math = NULL, *fsum = NULL, *result = NULL;
    if (!PyArg_ParseTuple(args, "OO", &left, &right)) return NULL;
    if ((!PyTuple_CheckExact(left) && !PyList_CheckExact(left)) ||
        (!PyTuple_CheckExact(right) && !PyList_CheckExact(right) && !PyMemoryView_Check(right))) {
        PyErr_SetString(PyExc_TypeError, "exact native sequences required"); return NULL;
    }
    Products *iterator = (Products *)ProductsType.tp_alloc(&ProductsType, 0);
    if (!iterator) return NULL;
    iterator->left = PySequence_Tuple(left);
    if (!iterator->left) goto done;
    iterator->size = PySequence_Fast_GET_SIZE(iterator->left);
    if (iterator->size < 1 || iterator->size > 65536) {
        PyErr_SetString(PyExc_ValueError, "bounded dimensions required"); goto done;
    }
    for (Py_ssize_t i=0; i<iterator->size; ++i) {
        PyObject *value=PyTuple_GET_ITEM(iterator->left, i);
        if (!PyFloat_CheckExact(value) || !isfinite(PyFloat_AS_DOUBLE(value)) || fabs(PyFloat_AS_DOUBLE(value)) > 1.) {
            PyErr_SetString(PyExc_ValueError, "finite normalized floats required"); goto done;
        }
    }
    if (PyMemoryView_Check(right)) {
        if (!PyMemoryView_GET_BASE(right) || !PyBytes_CheckExact(PyMemoryView_GET_BASE(right))) {
            PyErr_SetString(PyExc_ValueError, "immutable bytes owner required"); goto done;
        }
        if (PyObject_GetBuffer(right, &iterator->buffer, PyBUF_FORMAT | PyBUF_C_CONTIGUOUS) < 0) goto done;
        if (iterator->buffer.ndim != 1 || iterator->buffer.itemsize != sizeof(double) || iterator->buffer.len != iterator->size*(Py_ssize_t)sizeof(double) ||
            !iterator->buffer.format || strcmp(iterator->buffer.format, "d") || !iterator->buffer.readonly) {
            PyErr_SetString(PyExc_ValueError, "readonly native double vector required"); goto done;
        }
    } else {
        iterator->right = PySequence_Tuple(right);
        if (!iterator->right) goto done;
        if (PySequence_Fast_GET_SIZE(iterator->right) != iterator->size) {
            PyErr_SetString(PyExc_ValueError, "dimension mismatch"); goto done;
        }
    }
    for (Py_ssize_t i=0; i<iterator->size; ++i) {
        double value;
        if (iterator->buffer.obj) memcpy(&value, (char *)iterator->buffer.buf+i*sizeof(double), sizeof(double));
        else {
            PyObject *item=PyTuple_GET_ITEM(iterator->right, i);
            if (!PyFloat_CheckExact(item)) {PyErr_SetString(PyExc_ValueError, "exact float required"); goto done;}
            value=PyFloat_AS_DOUBLE(item);
        }
        if (!isfinite(value) || fabs(value) > 1.) {PyErr_SetString(PyExc_ValueError, "finite normalized floats required"); goto done;}
    }
    math = PyImport_ImportModule("math");
    if (!math) goto done;
    fsum = PyObject_GetAttrString(math, "fsum");
    if (!fsum) goto done;
    result = PyObject_CallOneArg(fsum, (PyObject *)iterator);
done:
    Py_XDECREF(math); Py_XDECREF(fsum); Py_DECREF(iterator);
    return result;
}
static PyMethodDef methods[] = {{"dot", dot, METH_VARARGS, "Streaming rounded products via Python fsum."}, {NULL, NULL, 0, NULL}};
static struct PyModuleDef module = {PyModuleDef_HEAD_INIT, .m_name="_numeric_products", .m_size=-1, .m_methods=methods};
PyMODINIT_FUNC PyInit__numeric_products(void) {
    if (PyType_Ready(&ProductsType) < 0) return NULL;
    PyObject *created=PyModule_Create(&module);
    if (!created) return NULL;
    if (PyModule_AddIntConstant(created, "KERNEL_ABI", 1) < 0 ||
        PyModule_AddStringConstant(created, "ARITHMETIC", "rounded-products-python-fsum/1") < 0) {
        Py_DECREF(created); return NULL;
    }
    return created;
}
