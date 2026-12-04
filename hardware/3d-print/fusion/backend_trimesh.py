"""trimesh/manifold backend for parts_v2.py, used to check geometry and write STLs."""
import math
import numpy as np
import trimesh

SEG = 128


def _frame(ld, wd):
    l = np.array(ld, float); l /= np.linalg.norm(l)
    w = np.array(wd, float); w /= np.linalg.norm(w)
    h = np.cross(l, w)
    return l, w, h


def box(c, s, ld=(1, 0, 0), wd=(0, 1, 0)):
    l, w, h = _frame(ld, wd)
    T = np.eye(4)
    T[:3, 0], T[:3, 1], T[:3, 2], T[:3, 3] = l, w, h, c
    return trimesh.creation.box(extents=s, transform=T)


def _frustum(L, r0, r1, n=SEG):
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    v = np.vstack([np.c_[r0 * np.cos(a), r0 * np.sin(a), np.zeros(n)],
                   np.c_[r1 * np.cos(a), r1 * np.sin(a), np.full(n, L)],
                   [[0, 0, 0], [0, 0, L]]])
    f = []
    for i in range(n):
        j = (i + 1) % n
        f += [[i, j, n + j], [i, n + j, n + i], [2 * n, j, i], [2 * n + 1, n + i, n + j]]
    m = trimesh.Trimesh(v, f, process=True)
    m.fix_normals()
    return m


def cyl(a, b, r, r2=None):
    a = np.array(a, float); b = np.array(b, float)
    d = b - a
    L = np.linalg.norm(d)
    m = _frustum(L, r, r if r2 is None else r2)
    z = d / L
    x = np.cross(z, [1, 0, 0]) if abs(z[0]) < 0.9 else np.cross(z, [0, 1, 0])
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    T = np.eye(4)
    T[:3, 0], T[:3, 1], T[:3, 2], T[:3, 3] = x, y, z, a
    m.apply_transform(T)
    return m


def U(a, b):
    return a.union(b, engine='manifold')


def D(a, b):
    return a.difference(b, engine='manifold')


def I(a, b):
    return a.intersection(b, engine='manifold')


def xform(m, cols, t):
    T = np.eye(4)
    for i in range(3):
        T[:3, i] = cols[i]
    T[:3, 3] = t
    m = m.copy()
    m.apply_transform(T)
    return m
