/* SPDX-License-Identifier: GPL-2.0-or-later
 * ARM32 OpenGL ES 2.0 workload for the supplied CMU EGL/GLESv2 libraries.
 * Calls only the public EGL/GLES API of the ORIGINAL libraries through dlopen,
 * draws into an off-screen pbuffer and prints glReadPixels rows. No ioctl or
 * command emulation and no libm: expected pixels are checked on the host.
 * Usage: gles-probe STAGE   (see the stage table at the end of this file)
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

enum { WIDTH = 64, HEIGHT = 48, LARGE_WIDTH = 800, LARGE_HEIGHT = 480 };
static int width = WIDTH, height = HEIGHT, step = 1;
typedef void *Handle;

static void failure(const char *step, unsigned code)
{
    printf("GLES FAIL step=%s code=0x%x\n", step, code);
    fflush(stdout);
    _exit(20);          /* No cleanup work after a failed GPU operation. */
}
static void note(const char *step)
{ printf("STEP %s\n", step); fflush(stdout); }

#define EGL_API(X) \
    X(eglGetDisplay, Handle, (void *)) \
    X(eglInitialize, unsigned, (Handle, int *, int *)) \
    X(eglQueryString, const char *, (Handle, int)) \
    X(eglBindAPI, unsigned, (unsigned)) \
    X(eglChooseConfig, unsigned, (Handle, const int *, Handle *, int, int *)) \
    X(eglCreatePbufferSurface, Handle, (Handle, Handle, const int *)) \
    X(eglCreateContext, Handle, (Handle, Handle, Handle, const int *)) \
    X(eglMakeCurrent, unsigned, (Handle, Handle, Handle, Handle)) \
    X(eglDestroyContext, unsigned, (Handle, Handle)) \
    X(eglDestroySurface, unsigned, (Handle, Handle)) \
    X(eglGetError, unsigned, (void))
#define GL_API(X) \
    X(glGetString, const char *, (unsigned)) \
    X(glGetError, unsigned, (void)) \
    X(glViewport, void, (int, int, int, int)) \
    X(glScissor, void, (int, int, int, int)) \
    X(glClearColor, void, (float, float, float, float)) \
    X(glClearDepthf, void, (float)) \
    X(glClear, void, (unsigned)) \
    X(glFinish, void, (void)) \
    X(glReadPixels, void, (int, int, int, int, unsigned, unsigned, void *)) \
    X(glEnable, void, (unsigned)) \
    X(glDisable, void, (unsigned)) \
    X(glBlendFunc, void, (unsigned, unsigned)) \
    X(glDepthFunc, void, (unsigned)) \
    X(glCullFace, void, (unsigned)) \
    X(glFrontFace, void, (unsigned)) \
    X(glClearStencil, void, (int)) \
    X(glStencilFunc, void, (unsigned, int, unsigned)) \
    X(glStencilOp, void, (unsigned, unsigned, unsigned)) \
    X(glStencilOpSeparate, void, (unsigned, unsigned, unsigned, unsigned)) \
    X(glCreateShader, unsigned, (unsigned)) \
    X(glShaderSource, void, (unsigned, int, const char **, const int *)) \
    X(glCompileShader, void, (unsigned)) \
    X(glGetShaderiv, void, (unsigned, unsigned, int *)) \
    X(glGetShaderInfoLog, void, (unsigned, int, int *, char *)) \
    X(glCreateProgram, unsigned, (void)) \
    X(glAttachShader, void, (unsigned, unsigned)) \
    X(glBindAttribLocation, void, (unsigned, unsigned, const char *)) \
    X(glLinkProgram, void, (unsigned)) \
    X(glGetProgramiv, void, (unsigned, unsigned, int *)) \
    X(glUseProgram, void, (unsigned)) \
    X(glGetUniformLocation, int, (unsigned, const char *)) \
    X(glUniform1i, void, (int, int)) \
    X(glUniform4f, void, (int, float, float, float, float)) \
    X(glVertexAttribPointer, void, (unsigned, int, unsigned, unsigned char, int, const void *)) \
    X(glEnableVertexAttribArray, void, (unsigned)) \
    X(glDrawArrays, void, (unsigned, int, int)) \
    X(glDrawElements, void, (unsigned, int, unsigned, const void *)) \
    X(glGenTextures, void, (int, unsigned *)) \
    X(glBindTexture, void, (unsigned, unsigned)) \
    X(glTexParameteri, void, (unsigned, unsigned, int)) \
    X(glTexImage2D, void, (unsigned, int, int, int, int, int, unsigned, unsigned, const void *)) \
    X(glPixelStorei, void, (unsigned, int)) \
    X(glLineWidth, void, (float)) \
    X(glBlendColor, void, (float, float, float, float)) \
    X(glBlendEquationSeparate, void, (unsigned, unsigned)) \
    X(glBlendFuncSeparate, void, (unsigned, unsigned, unsigned, unsigned)) \
    X(glColorMask, void, (unsigned char, unsigned char, unsigned char, unsigned char)) \
    X(glPolygonOffset, void, (float, float)) \
    X(glGenFramebuffers, void, (int, unsigned *)) \
    X(glBindFramebuffer, void, (unsigned, unsigned)) \
    X(glFramebufferTexture2D, void, (unsigned, unsigned, unsigned, unsigned, int)) \
    X(glCheckFramebufferStatus, unsigned, (unsigned)) \
    X(glGenBuffers, void, (int, unsigned *)) \
    X(glBindBuffer, void, (unsigned, unsigned)) \
    X(glBufferData, void, (unsigned, long, const void *, unsigned)) \
    X(glGenerateMipmap, void, (unsigned)) \
    X(glTexSubImage2D, void, (unsigned, int, int, int, int, int, unsigned, unsigned, const void *)) \
    X(glCopyTexSubImage2D, void, (unsigned, int, int, int, int, int, int, int)) \
    X(glCompressedTexImage2D, void, (unsigned, int, unsigned, int, int, int, int, const void *)) \
    X(glUniform4fv, void, (int, int, const float *)) \
    X(glUniform1iv, void, (int, int, const int *)) \
    X(glActiveTexture, void, (unsigned))
#define DECLARE(name, type, args) static type (*name) args;
EGL_API(DECLARE)
GL_API(DECLARE)

static void bind_symbol(void *library, const char *name, void *target)
{
    void *symbol = dlsym(library, name);
    if (!symbol) failure(name, 0);
    memcpy(target, &symbol, sizeof symbol);
}
static void bind_second(int api);
static void bind_all(int api)
{
    void *egl = dlopen("libEGL.so.1", RTLD_NOW | RTLD_GLOBAL);
    if (!egl) { printf("DLOPEN %s\n", dlerror()); failure("dlopen EGL", 0); }
#define BIND_EGL(name, type, args) bind_symbol(egl, #name, &name);
#define BIND_GL(name, type, args) bind_symbol(library, #name, &name);
    EGL_API(BIND_EGL)
    if (api) {
        bind_second(api);
    } else {
        void *library = dlopen("libGLESv2.so.2", RTLD_NOW | RTLD_GLOBAL);
        if (!library) { printf("DLOPEN %s\n", dlerror()); failure("dlopen GLESv2", 0); }
        GL_API(BIND_GL)
    }
}
static void *extension(const char *name)        /* libGLESv2 is loaded with RTLD_GLOBAL */
{
    void *symbol = dlsym(RTLD_DEFAULT, name);
    if (!symbol) failure(name, 0);
    return symbol;
}
static void gl_check(const char *step)
{
    unsigned error = glGetError();
    if (error) failure(step, error);
}

static unsigned shader(unsigned kind, const char *source)
{
    int ok = 0;
    char text[512] = "";
    unsigned object = glCreateShader(kind);
    glShaderSource(object, 1, &source, NULL);
    glCompileShader(object);
    glGetShaderiv(object, 0x8b81, &ok);
    if (!ok) {
        glGetShaderInfoLog(object, sizeof text, NULL, text);
        printf("SHADER LOG %s\n", text);
        failure("compile", kind);
    }
    return object;
}
static unsigned program(const char *vertex, const char *fragment)
{
    int ok = 0;
    note("compile");
    unsigned object = glCreateProgram();
    glAttachShader(object, shader(0x8b31, vertex));
    glAttachShader(object, shader(0x8b30, fragment));
    glBindAttribLocation(object, 0, "p");
    glBindAttribLocation(object, 1, "a");
    glBindAttribLocation(object, 2, "f");
    note("link");
    glLinkProgram(object);
    glGetProgramiv(object, 0x8b82, &ok);
    if (!ok) failure("link", 0);
    glUseProgram(object);
    gl_check("program");
    return object;
}
static void attribute(unsigned index, int size, const float *data)
{
    glVertexAttribPointer(index, size, 0x1406, 0, 0, data);
    glEnableVertexAttribArray(index);
}

#define VS_PLAIN "attribute vec4 p; void main(){ gl_Position = p; }"
#define VS_VARY "attribute vec4 p; attribute vec4 a; varying vec4 v;" \
                "void main(){ gl_Position = p; v = a; }"
#define FS_FLAT "precision mediump float; uniform vec4 c; void main(){ gl_FragColor = c; }"
#define FS_VARY "precision mediump float; varying vec4 v; void main(){ gl_FragColor = v; }"
#define FS_TEX "precision mediump float; varying vec4 v; uniform sampler2D t;" \
               "void main(){ gl_FragColor = texture2D(t, v.xy); }"
#define FS_MATH "precision highp float; varying vec4 v; void main(){" \
    "float s = sin(v.x * 6.0); float q = sqrt(v.y);" \
    "if (v.x + v.y > 1.5) discard;" \
    "gl_FragColor = vec4(s * 0.5 + 0.5, q, max(v.x, v.y) * fract(v.x * 4.0), 1.0); }"

static const float triangle[] = { -0.75f, -0.75f, 0, 1,  0.75f, -0.75f, 0, 1,  -0.75f, 0.75f, 0, 1 };
static const float colors[] = { 1, 0, 0, 1,  0, 1, 0, 1,  0, 0, 1, 1 };
static const float quad[] = { -1, -1, 0, 1,  1, -1, 0, 1,  -1, 1, 0, 1,  1, 1, 0, 1 };
static const float unit[] = { 0, 0, 0, 1,  1, 0, 0, 1,  0, 1, 0, 1,  1, 1, 0, 1 };

/* Left: counter-clockwise (front). Right: clockwise (back). */
static const float pair[] = { -0.9f, -0.5f, 0, 1,  -0.1f, -0.5f, 0, 1,  -0.9f, 0.5f, 0, 1,
                              0.1f, -0.5f, 0, 1,  0.1f, 0.5f, 0, 1,  0.9f, -0.5f, 0, 1 };

static void flat(float r, float g, float b, float a)
{
    unsigned object = program(VS_PLAIN, FS_FLAT);
    glUniform4f(glGetUniformLocation(object, "c"), r, g, b, a);
}
static void draw_info(void) { printf("EXT %s\n", glGetString(0x1f03)); }
static void draw_clear(void)
{ glClearColor(0.2f, 0.4f, 0.6f, 1); glClear(0x4000); }
static void draw_scissor(void)
{
    draw_clear();
    glEnable(0x0c11); glScissor(5, 7, 30, 20);
    glClearColor(1, 0, 0, 1); glClear(0x4000);
    glDisable(0x0c11);
}
static void draw_triangle(void)
{ draw_clear(); flat(1, 0.5f, 0.25f, 1); attribute(0, 4, triangle); note("draw"); glDrawArrays(4, 0, 3); }
static void draw_varying(void)
{
    draw_clear(); program(VS_VARY, FS_VARY);
    attribute(0, 4, triangle); attribute(1, 4, colors); note("draw"); glDrawArrays(4, 0, 3);
}
static void draw_indexed(void)
{
    static const unsigned short order[] = { 0, 1, 2, 2, 1, 3 };
    draw_clear(); program(VS_VARY, FS_VARY);
    attribute(0, 4, quad); attribute(1, 4, unit); note("draw");
    glDrawElements(4, 6, 0x1403, order);
}
static void draw_blend(void)
{
    draw_clear(); flat(1, 0, 0, 0.5f);
    glEnable(0x0be2); glBlendFunc(0x0302, 0x0303);
    attribute(0, 4, triangle); note("draw"); glDrawArrays(4, 0, 3);
}
static void draw_depth(void)
{
    static const float front[] = { -0.75f, -0.75f, -0.5f, 1,  0.75f, -0.75f, -0.5f, 1,  -0.75f, 0.75f, -0.5f, 1 };
    static const float back[] = { -1, -1, 0.5f, 1,  1, -1, 0.5f, 1,  -1, 1, 0.5f, 1,  1, 1, 0.5f, 1 };
    glClearColor(0.2f, 0.4f, 0.6f, 1); glClearDepthf(1); glClear(0x4100);
    unsigned object = program(VS_PLAIN, FS_FLAT);
    int c = glGetUniformLocation(object, "c");
    glEnable(0x0b71); glDepthFunc(0x0201);
    glUniform4f(c, 1, 0, 0, 1); attribute(0, 4, front); note("draw"); glDrawArrays(4, 0, 3);
    glUniform4f(c, 0, 1, 0, 1); attribute(0, 4, back); note("draw"); glDrawArrays(5, 0, 4);
}
static void textured(int filter)
{
    static unsigned char texels[16 * 16 * 4];
    unsigned name = 0;
    for (unsigned y = 0; y < 16; y++) for (unsigned x = 0; x < 16; x++) {
        unsigned char *t = texels + (y * 16 + x) * 4;
        t[0] = (unsigned char)(x * 17); t[1] = (unsigned char)(y * 17);
        t[2] = (unsigned char)((x ^ y) * 17); t[3] = 255;
    }
    draw_clear();
    unsigned object = program(VS_VARY, FS_TEX);
    note("texture");
    glGenTextures(1, &name); glBindTexture(0x0de1, name);
    glTexParameteri(0x0de1, 0x2801, filter); glTexParameteri(0x0de1, 0x2800, filter);
    glTexParameteri(0x0de1, 0x2802, 0x812f); glTexParameteri(0x0de1, 0x2803, 0x812f);
    glTexImage2D(0x0de1, 0, 0x1908, 16, 16, 0, 0x1908, 0x1401, texels);
    glUniform1i(glGetUniformLocation(object, "t"), 0);
    gl_check("texture");
    attribute(0, 4, quad); attribute(1, 4, unit); note("draw"); glDrawArrays(5, 0, 4);
}
static void draw_texture(void) { textured(0x2600); }
static void draw_linear(void) { textured(0x2601); }
static void draw_math(void)
{
    draw_clear(); program(VS_VARY, FS_MATH);
    attribute(0, 4, quad); attribute(1, 4, unit); note("draw"); glDrawArrays(5, 0, 4);
}

static void draw_perspective(void)
{
    /* A floor from behind the eye (w < 0) to the far distance. */
    static const float floor_quad[] = { -1, -1, -0.6f, -0.5f,  1, -1, -0.6f, -0.5f,
                                        -4, 0, 3.6f, 4,  4, 0, 3.6f, 4 };
    draw_clear(); program(VS_VARY, FS_VARY);
    attribute(0, 4, floor_quad); attribute(1, 4, unit); note("draw"); glDrawArrays(5, 0, 4);
}
static void draw_cull(void)
{
    draw_clear(); flat(1, 1, 0, 1);
    glEnable(0x0b44); glCullFace(0x0405);
    attribute(0, 4, pair); note("draw"); glDrawArrays(4, 0, 6);
}
static void draw_frontface(void) { glFrontFace(0x0900); draw_cull(); }
static void draw_stencil(void)
{
    /* Front faces store 5, back faces count up to 1; two masked quads follow. */
    glClearColor(0.2f, 0.4f, 0.6f, 1); glClearStencil(0); glClear(0x4400);
    unsigned object = program(VS_PLAIN, FS_FLAT);
    int c = glGetUniformLocation(object, "c");
    glEnable(0x0b90);
    glStencilFunc(0x0207, 5, 255);
    glStencilOpSeparate(0x0404, 0x1e00, 0x1e00, 0x1e01);
    glStencilOpSeparate(0x0405, 0x1e00, 0x1e00, 0x1e02);
    glUniform4f(c, 1, 0, 0, 1); attribute(0, 4, pair); note("draw"); glDrawArrays(4, 0, 6);
    glStencilOp(0x1e00, 0x1e00, 0x1e00);
    glStencilFunc(0x0202, 1, 255);
    glUniform4f(c, 0, 1, 0, 1); attribute(0, 4, quad); note("draw"); glDrawArrays(5, 0, 4);
    glStencilFunc(0x0202, 0, 255);
    glUniform4f(c, 1, 1, 1, 1); note("draw"); glDrawArrays(5, 0, 4);
}
static void draw_mipmap(void)
{
    /* One colour per level; 64 texels over 16 pixels select level 2. */
    static const float quarter[] = { -1, -1, 0, 1,  -0.5f, -1, 0, 1,  -1, -0.333333343f, 0, 1,  -0.5f, -0.333333343f, 0, 1 };
    static const unsigned char level[7][4] = { {255, 0, 0, 255}, {0, 255, 0, 255}, {0, 0, 255, 255},
        {255, 255, 0, 255}, {0, 255, 255, 255}, {255, 0, 255, 255}, {255, 255, 255, 255} };
    static unsigned char texels[64 * 64 * 4];
    unsigned name = 0;
    draw_clear(); unsigned object = program(VS_VARY, FS_TEX);
    glGenTextures(1, &name); glBindTexture(0x0de1, name);
    glTexParameteri(0x0de1, 0x2801, 0x2700); glTexParameteri(0x0de1, 0x2800, 0x2600);
    for (unsigned n = 0; n < 7; n++) {
        for (unsigned i = 0; i < sizeof texels; i++) texels[i] = level[n][i & 3];
        glTexImage2D(0x0de1, (int)n, 0x1908, 64 >> n, 64 >> n, 0, 0x1908, 0x1401, texels);
    }
    glUniform1i(glGetUniformLocation(object, "t"), 0);
    gl_check("texture");
    attribute(0, 4, quarter); attribute(1, 4, unit); note("draw"); glDrawArrays(5, 0, 4);
}
static void draw_rgb565(void)
{
    static unsigned short texels[16 * 16];
    unsigned name = 0;
    for (unsigned i = 0; i < 256; i++) texels[i] = (unsigned short)((i % 16 * 2) << 11 | (i / 16 * 4) << 5 | (31 - i % 16));
    draw_clear(); unsigned object = program(VS_VARY, FS_TEX);
    glGenTextures(1, &name); glBindTexture(0x0de1, name);
    glTexParameteri(0x0de1, 0x2801, 0x2600); glTexParameteri(0x0de1, 0x2800, 0x2600);
    glTexImage2D(0x0de1, 0, 0x1907, 16, 16, 0, 0x1907, 0x8363, texels);
    glUniform1i(glGetUniformLocation(object, "t"), 0);
    gl_check("texture");
    attribute(0, 4, quad); attribute(1, 4, unit); note("draw"); glDrawArrays(5, 0, 4);
}

/* ---- Second group: the rest of OpenGL ES 2.0 ---- */
static unsigned texture(unsigned target, int filter, int wrap_s, int wrap_t)
{
    unsigned name = 0;
    glGenTextures(1, &name); glBindTexture(target, name);
    glTexParameteri(target, 0x2801, filter); glTexParameteri(target, 0x2800, filter == 0x2600 ? 0x2600 : 0x2601);
    glTexParameteri(target, 0x2802, wrap_s); glTexParameteri(target, 0x2803, wrap_t);
    return name;
}
static void sampler(unsigned object) { glUniform1i(glGetUniformLocation(object, "t"), 0); gl_check("texture"); }
static void draw_quad(void) { attribute(0, 4, quad); attribute(1, 4, unit); note("draw"); glDrawArrays(5, 0, 4); }
static void pixels(float *to, float x, float y)     /* 64x48 window coordinates */
{ to[0] = x / 32 - 1; to[1] = y / 24 - 1; to[2] = 0; to[3] = 1; }
static unsigned framebuffer(unsigned name)
{
    unsigned object = 0;
    glGenFramebuffers(1, &object); glBindFramebuffer(0x8d40, object);
    glFramebufferTexture2D(0x8d40, 0x8ce0, 0x0de1, name, 0);
    if (glCheckFramebufferStatus(0x8d40) != 0x8cd5) failure("framebuffer", glCheckFramebufferStatus(0x8d40));
    return object;
}

static void draw_points(void)
{
    static const float sizes[] = { 8, 0, 0, 1,  12, 1, 0, 1 };
    static float at[8];
    pixels(at, 16, 12); pixels(at + 4, 44, 30);
    draw_clear();
    program("attribute vec4 p; attribute vec4 a; varying float b;"
            "void main(){ gl_Position = p; gl_PointSize = a.x; b = a.y; }",
            "precision mediump float; varying float b; void main(){ gl_FragColor = vec4(gl_PointCoord, b, 1.0); }");
    attribute(0, 4, at); attribute(1, 4, sizes); note("draw"); glDrawArrays(0, 0, 2);
}
static void draw_lines(void)
{
    static const float ends[] = { 5.5f, 10.5f, 50.5f, 10.5f,  3.5f, 5.5f, 3.5f, 40.5f,  10.5f, 16.5f, 30.5f, 36.5f };
    static const float loop[] = { 40.5f, 18.5f, 55.5f, 18.5f, 55.5f, 33.5f, 40.5f, 33.5f };
    static const float wide[] = { 8, 44, 60, 44 };
    static float at[6 * 4];
    draw_clear(); unsigned object = program(VS_PLAIN, FS_FLAT);
    int c = glGetUniformLocation(object, "c");
    attribute(0, 4, at);
    glUniform4f(c, 1, 0, 0, 1);
    for (unsigned i = 0; i < 6; i++) pixels(at + i * 4, ends[i * 2], ends[i * 2 + 1]);
    note("draw"); glDrawArrays(1, 0, 6); glFinish();
    glUniform4f(c, 0, 1, 0, 1);
    for (unsigned i = 0; i < 4; i++) pixels(at + i * 4, loop[i * 2], loop[i * 2 + 1]);
    note("draw"); glDrawArrays(2, 0, 4); glFinish();
    glUniform4f(c, 1, 1, 0, 1); glLineWidth(4);
    for (unsigned i = 0; i < 2; i++) pixels(at + i * 4, wide[i * 2], wide[i * 2 + 1]);
    note("draw"); glDrawArrays(3, 0, 2);
}
static void draw_cube(void)
{
    /* Six 20x24 cells, each looking at one face over -0.9..0.9. */
    static unsigned char texels[8 * 8 * 4];
    static float ways[4 * 4];
    unsigned object;
    draw_clear(); texture(0x8513, 0x2600, 0x812f, 0x812f);
    for (unsigned face = 0; face < 6; face++) {
        for (unsigned i = 0; i < 64; i++) {
            texels[i * 4] = (unsigned char)(i % 8 * 36); texels[i * 4 + 1] = (unsigned char)(i / 8 * 36);
            texels[i * 4 + 2] = (unsigned char)(face * 50); texels[i * 4 + 3] = 255;
        }
        glTexImage2D(0x8515 + face, 0, 0x1908, 8, 8, 0, 0x1908, 0x1401, texels);
    }
    object = program(VS_VARY, "precision mediump float; varying vec4 v; uniform samplerCube t;"
                              "void main(){ gl_FragColor = textureCube(t, v.xyz); }");
    sampler(object);
    for (unsigned face = 0; face < 6; face++) {
        for (unsigned i = 0; i < 4; i++) {
            float u = i & 1 ? 0.9f : -0.9f, v = i & 2 ? 0.9f : -0.9f, major = face & 1 ? -1 : 1;
            float *w = ways + i * 4;
            w[face / 2] = major; w[(face / 2 + 1) % 3] = u; w[(face / 2 + 2) % 3] = v; w[3] = 1;
        }
        glViewport((int)(face % 3) * 20, (int)(face / 3) * 24, 20, 24);
        attribute(0, 4, quad); attribute(1, 4, ways); note("draw"); glDrawArrays(5, 0, 4); glFinish();
    }
}
static void draw_target(int format, int type)
{
    /* The triangle in a 32x32 texture, then the texture on the screen. */
    unsigned name = texture(0x0de1, 0x2600, 0x812f, 0x812f), object;
    glTexImage2D(0x0de1, 0, format, 32, 32, 0, (unsigned)format, (unsigned)type, NULL);
    framebuffer(name);
    glViewport(0, 0, 32, 32);
    draw_clear(); program(VS_VARY, FS_VARY);
    attribute(0, 4, triangle); attribute(1, 4, colors); note("draw"); glDrawArrays(4, 0, 3);
    gl_check("target");
    glBindFramebuffer(0x8d40, 0); glViewport(0, 0, width, height);
    object = program(VS_VARY, FS_TEX); sampler(object);
    draw_quad();
}
static void draw_fbo(void) { draw_target(0x1908, 0x1401); }
static void draw_dither(void) { glEnable(0x0bd0); draw_target(0x1907, 0x8363); }
static void draw_nodither(void) { glDisable(0x0bd0); draw_target(0x1907, 0x8363); }
static void draw_formats(void)
{
    static const unsigned kinds[6][2] = { {0x1906, 0x1401}, {0x1909, 0x1401}, {0x190a, 0x1401},
                                          {0x1908, 0x8033}, {0x1908, 0x8034}, {0x1907, 0x1401} };
    draw_clear(); unsigned object = program(VS_VARY, FS_TEX);
    glPixelStorei(0x0cf5, 1);
    for (unsigned kind = 0; kind < 6; kind++) {
        static unsigned char b[48];
        static unsigned short h[16];
        for (unsigned n = 0; n < 16; n++) {
            unsigned x = n % 4, y = n / 4;
            if (kind < 2) b[n] = (unsigned char)(n * 17);
            else if (kind == 2) { b[n * 2] = (unsigned char)(n * 17); b[n * 2 + 1] = (unsigned char)(255 - n * 17); }
            else if (kind == 3) h[n] = (unsigned short)((x * 5) << 12 | (y * 5) << 8 | n << 4 | (15 - n));
            else if (kind == 4) h[n] = (unsigned short)((x * 10) << 11 | (y * 10) << 6 | (n * 2) << 1 | (n & 1));
            else { b[n * 3] = (unsigned char)(n * 17); b[n * 3 + 1] = (unsigned char)(255 - n * 17); b[n * 3 + 2] = (unsigned char)(x * 85); }
        }
        texture(0x0de1, 0x2600, 0x812f, 0x812f);
        glTexImage2D(0x0de1, 0, (int)kinds[kind][0], 4, 4, 0, kinds[kind][0], kinds[kind][1],
                     kind == 3 || kind == 4 ? (const void *)h : b);
        sampler(object); glViewport((int)kind * 8, 0, 8, height);
        draw_quad(); glFinish();
    }
}
static void ramp(void)                  /* the 16x16 picture of the texture stage */
{
    static unsigned char texels[16 * 16 * 4];
    for (unsigned y = 0; y < 16; y++) for (unsigned x = 0; x < 16; x++) {
        unsigned char *t = texels + (y * 16 + x) * 4;
        t[0] = (unsigned char)(x * 17); t[1] = (unsigned char)(y * 17);
        t[2] = (unsigned char)((x ^ y) * 17); t[3] = 255;
    }
    glTexImage2D(0x0de1, 0, 0x1908, 16, 16, 0, 0x1908, 0x1401, texels);
}
static void draw_wrap(void)
{
    static const float three[] = { -1, -1, 0, 1,  2, -1, 0, 1,  -1, 2, 0, 1,  2, 2, 0, 1 };
    draw_clear(); unsigned object = program(VS_VARY, FS_TEX);
    texture(0x0de1, 0x2600, 0x2901, 0x8370); ramp(); sampler(object);
    attribute(0, 4, quad); attribute(1, 4, three); note("draw"); glDrawArrays(5, 0, 4);
}
static void draw_trilinear(void)
{
    /* 2^1.5 texels per pixel: half of level 1 and half of level 2. */
    static const float far[] = { 0, 0, 0, 1,  2.828427f, 0, 0, 1,  0, 2.121320f, 0, 1,  2.828427f, 2.121320f, 0, 1 };
    static unsigned char texels[64 * 64 * 4];
    draw_clear(); unsigned object = program(VS_VARY, FS_TEX);
    texture(0x0de1, 0x2703, 0x2901, 0x2901);
    for (int n = 0; n < 7; n++) {
        for (unsigned i = 0; i < 64 * 64; i++) {
            texels[i * 4] = n == 1 ? 200 : 40; texels[i * 4 + 1] = n == 2 ? 240 : 0;
            texels[i * 4 + 2] = (unsigned char)(n * 20); texels[i * 4 + 3] = 255;
        }
        glTexImage2D(0x0de1, n, 0x1908, 64 >> n, 64 >> n, 0, 0x1908, 0x1401, texels);
    }
    sampler(object); attribute(0, 4, quad); attribute(1, 4, far); note("draw"); glDrawArrays(5, 0, 4);
}
static void draw_genmip(void)
{
    static const float corner[] = { -1, -1, 0, 1,  -0.75f, -1, 0, 1,  -1, -0.6666667f, 0, 1,  -0.75f, -0.6666667f, 0, 1 };
    draw_clear(); unsigned object = program(VS_VARY, FS_TEX);
    texture(0x0de1, 0x2700, 0x812f, 0x812f); ramp(); glGenerateMipmap(0x0de1); sampler(object);
    attribute(0, 4, corner); attribute(1, 4, unit); note("draw"); glDrawArrays(5, 0, 4);
}
static void draw_etc1(void)
{
    static const unsigned char blocks[4][8] = {
        { 0x3c, 0xa5, 0x0f, 0x24, 0x12, 0x34, 0x56, 0x78 }, { 0xf0, 0x5a, 0x81, 0x6d, 0x9a, 0xbc, 0xde, 0xf0 },
        { 0x82, 0x45, 0xc3, 0x92, 0x0f, 0xf0, 0xaa, 0x55 }, { 0x7f, 0x21, 0x9c, 0xff, 0x31, 0x72, 0x05, 0xe9 } };
    draw_clear(); unsigned object = program(VS_VARY, FS_TEX);
    texture(0x0de1, 0x2600, 0x812f, 0x812f);
    glCompressedTexImage2D(0x0de1, 0, 0x8d64, 8, 8, 0, sizeof blocks, blocks);
    sampler(object); draw_quad();
}
static void draw_npot(void)
{
    static unsigned char texels[10 * 6 * 4];
    for (unsigned i = 0; i < 60; i++) {
        texels[i * 4] = (unsigned char)(i % 10 * 28); texels[i * 4 + 1] = (unsigned char)(i / 10 * 51);
        texels[i * 4 + 2] = (unsigned char)(i * 4); texels[i * 4 + 3] = 255;
    }
    draw_clear(); unsigned object = program(VS_VARY, FS_TEX);
    texture(0x0de1, 0x2600, 0x812f, 0x812f);
    glTexImage2D(0x0de1, 0, 0x1908, 10, 6, 0, 0x1908, 0x1401, texels);
    sampler(object); glViewport(0, 0, 40, 48); draw_quad();
}
static void draw_subimage(void)
{
    /* The ramp; a white square written into it; the corner of the screen copied into it. */
    static unsigned char white[4 * 4 * 4];
    memset(white, 255, sizeof white);
    draw_clear(); unsigned object = program(VS_VARY, FS_TEX);
    texture(0x0de1, 0x2600, 0x812f, 0x812f); ramp();
    glTexSubImage2D(0x0de1, 0, 3, 5, 4, 4, 0x1908, 0x1401, white);
    glCopyTexSubImage2D(0x0de1, 0, 9, 10, 0, 0, 4, 4);
    sampler(object); draw_quad();
}
static void draw_indices(void)
{
    static const float at[] = { -1, -1, 0, 1,  0, -1, 0, 1,  1, -1, 0, 1,  -1, 1, 0, 1,  0, 1, 0, 1,  1, 1, 0, 1 };
    static const float value[] = { 1, 0, 1, 1,  0.5f, 0, 1, 1,  0, 0, 1, 1,  1, 1, 1, 1,  0.5f, 1, 1, 1,  0, 1, 1, 1 };
    static const unsigned char left[] = { 0, 1, 3, 3, 1, 4 };
    static const unsigned right[] = { 1, 2, 4, 4, 2, 5 };
    draw_clear(); program(VS_VARY, FS_VARY);
    attribute(0, 4, at); attribute(1, 4, value); note("draw");
    glDrawElements(4, 6, 0x1401, left); glDrawElements(4, 6, 0x1405, right);
}
static void draw_blendmodes(void)
{
    /* equation, equation alpha, source, destination, source alpha, destination alpha */
    static const unsigned modes[8][6] = {
        { 0x8006, 0x8006, 1, 1, 1, 0 },                 { 0x800a, 0x8006, 1, 1, 0, 1 },
        { 0x800b, 0x8006, 1, 1, 1, 0 },                 { 0x8006, 0x800b, 0x0306, 0, 1, 1 },
        { 0x8006, 0x8006, 0x0307, 0x0301, 1, 0 },       { 0x8006, 0x8006, 0x8001, 0x8002, 0x8003, 0x8004 },
        { 0x8006, 0x8006, 0x0308, 1, 1, 0 },            { 0x8006, 0x8006, 0x0305, 0x0304, 0x0303, 0x0302 } };
    glClearColor(0.2f, 0.4f, 0.6f, 0.4f); glClear(0x4000); flat(0.8f, 0.3f, 0.5f, 0.6f);
    glEnable(0x0be2); glBlendColor(0.1f, 0.7f, 0.9f, 0.25f);
    attribute(0, 4, quad);
    for (unsigned n = 0; n < 8; n++) {
        const unsigned *m = modes[n];
        glBlendEquationSeparate(m[0], m[1]); glBlendFuncSeparate(m[2], m[3], m[4], m[5]);
        glViewport((int)n * 8, 0, 8, height); note("draw"); glDrawArrays(5, 0, 4);
    }
}
static void draw_mask(void)
{
    draw_clear(); flat(1, 1, 1, 0.5f); glColorMask(1, 0, 1, 0);
    attribute(0, 4, triangle); note("draw"); glDrawArrays(4, 0, 3);
}
static void draw_offset(void)
{
    glClearColor(0.2f, 0.4f, 0.6f, 1); glClearDepthf(1); glClear(0x4100);
    unsigned object = program(VS_PLAIN, FS_FLAT);
    int c = glGetUniformLocation(object, "c");
    glEnable(0x0b71); glDepthFunc(0x0201); attribute(0, 4, quad);
    glUniform4f(c, 0, 1, 0, 1); note("draw"); glDrawArrays(5, 0, 4);
    glUniform4f(c, 1, 0, 0, 1); glEnable(0x8037);
    glViewport(0, 0, 32, 48); glPolygonOffset(-1, -4); note("draw"); glDrawArrays(5, 0, 4);
    glViewport(32, 0, 32, 48); glPolygonOffset(1, 4); note("draw"); glDrawArrays(5, 0, 4);
}
static void draw_loops(void)
{
    /* A loop, a call, whole numbers, a matrix, and an array read by a vertex index. */
    static const float steps[] = { 0.25f, 0, 0, 0,  0.125f, 0.25f, 0, 0,  0.25f, 0.25f, 0.5f, 0,  0.125f, 0.25f, 0.25f, 1 };
    static const float value[] = { 0, 0, 0, 1,  1, 0, 1, 1,  0, 1, 2, 1,  1, 1, 3, 1 };
    draw_clear();
    unsigned object = program(
        "attribute vec4 p; attribute vec4 a; varying vec4 v; varying vec4 e; uniform vec4 k[4];"
        "void main(){ gl_Position = p; v = a; e = k[int(a.z)]; }",
        "precision highp float; varying vec4 v; varying vec4 e; uniform vec4 k[4];"
        "vec4 part(int n, int top){ return n <= top ? k[n] : vec4(0.0); }"
        "void main(){ int top = int(v.x * 4.0); vec4 s = vec4(0.0);"
        "for (int n = 0; n < 4; n++) { s += part(n, top); if (n == 2 && v.y > 0.5) break; }"
        "mat3 m = mat3(0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 1.0, 0.0, 0.0);"
        "gl_FragColor = vec4(m * s.rgb, 1.0) + e * 0.0001; }");
    glUniform4fv(glGetUniformLocation(object, "k"), 4, steps);
    gl_check("uniforms");
    attribute(0, 4, quad); attribute(1, 4, value); note("draw"); glDrawArrays(5, 0, 4);
}
static void draw_derivative(void)
{
    draw_clear();
    program(VS_VARY, "#extension GL_OES_standard_derivatives : enable\n"
            "precision highp float; varying vec4 v; void main(){"
            "gl_FragColor = vec4(dFdx(v.x) * 32.0, abs(dFdy(v.y)) * 12.0, fwidth(v.x) * 48.0, 1.0); }");
    draw_quad();
}
static void draw_attributes(void)
{
    /* One buffer object: 16-bit positions, 8-bit colours, a 16.16 number. */
    static const struct { short at[2]; unsigned char color[4]; int fixed; } data[3] = {
        { { -24575, -24575 }, { 0, 255, 0, 255 }, 0 }, { { 24575, -24575 }, { 0, 0, 255, 255 }, 32768 },
        { { -24575, 24575 }, { 255, 0, 0, 255 }, 65536 } };
    unsigned buffer = 0;
    draw_clear();
    program("attribute vec2 p; attribute vec4 a; attribute float f; varying vec4 v;"
            "void main(){ gl_Position = vec4(p, 0.0, 1.0); v = a; v.a = 1.0 - f * 0.5; }", FS_VARY);
    glGenBuffers(1, &buffer); glBindBuffer(0x8892, buffer); glBufferData(0x8892, sizeof data, data, 0x88e4);
    glVertexAttribPointer(0, 2, 0x1402, 1, 12, (void *)0); glEnableVertexAttribArray(0);
    glVertexAttribPointer(1, 4, 0x1401, 1, 12, (void *)4); glEnableVertexAttribArray(1);
    glVertexAttribPointer(2, 1, 0x140c, 0, 12, (void *)8); glEnableVertexAttribArray(2);
    note("draw"); glDrawArrays(4, 0, 3);
}

/* ---- Third group: extensions the library announces, and shader functions ---- */
static void solid_levels(unsigned target, int size)
{
    static const unsigned char level[7][4] = { {255, 0, 0, 255}, {0, 255, 0, 255}, {0, 0, 255, 255},
        {255, 255, 0, 255}, {0, 255, 255, 255}, {255, 0, 255, 255}, {255, 255, 255, 255} };
    static unsigned char texels[64 * 64 * 4];
    for (int n = 0; size >> n; n++) {
        for (unsigned i = 0; i < sizeof texels; i++) texels[i] = level[n][i & 3];
        glTexImage2D(target, n, 0x1908, size >> n, size >> n, 0, 0x1908, 0x1401, texels);
    }
}
static void draw_anisotropic(void)
{
    /* One texel per pixel upwards, four sideways: level 2 without the extension. */
    static const float wide[] = { 0, 0, 0, 1,  4, 0, 0, 1,  0, 0.75f, 0, 1,  4, 0.75f, 0, 1 };
    draw_clear(); unsigned object = program(VS_VARY, FS_TEX);
    texture(0x0de1, 0x2703, 0x2901, 0x2901); solid_levels(0x0de1, 64);
    glTexParameteri(0x0de1, 0x84fe, 8);
    sampler(object); attribute(0, 4, quad); attribute(1, 4, wide); note("draw"); glDrawArrays(5, 0, 4);
}
static void draw_border(void)
{
    static const float around[] = { -0.5f, -0.5f, 0, 1,  1.5f, -0.5f, 0, 1,  -0.5f, 1.5f, 0, 1,  1.5f, 1.5f, 0, 1 };
    draw_clear(); unsigned object = program(VS_VARY, FS_TEX);
    texture(0x0de1, 0x2600, 0x812d, 0x812d); ramp();
    sampler(object); attribute(0, 4, quad); attribute(1, 4, around); note("draw"); glDrawArrays(5, 0, 4);
}
static void draw_depthtexture(void)
{
    /* A slope is drawn into a depth texture, then shown as brightness. */
    static const float slope[] = { -1, -1, -1, 1,  1, -1, 1, 1,  -1, 1, -1, 1,  1, 1, 1, 1 };
    unsigned color = texture(0x0de1, 0x2600, 0x812f, 0x812f), depth, object;
    glTexImage2D(0x0de1, 0, 0x1908, 64, 48, 0, 0x1908, 0x1401, NULL);
    depth = texture(0x0de1, 0x2600, 0x812f, 0x812f);
    glTexImage2D(0x0de1, 0, 0x1902, 64, 48, 0, 0x1902, 0x1405, NULL);
    gl_check("depth texture");
    glBindFramebuffer(0x8d40, framebuffer(color));
    glFramebufferTexture2D(0x8d40, 0x8d00, 0x0de1, depth, 0);
    if (glCheckFramebufferStatus(0x8d40) != 0x8cd5) failure("depth target", glCheckFramebufferStatus(0x8d40));
    glClearDepthf(1); glClear(0x4100); flat(1, 1, 1, 1);
    glEnable(0x0b71); glDepthFunc(0x0203); attribute(0, 4, slope); note("draw"); glDrawArrays(5, 0, 4);
    glBindFramebuffer(0x8d40, 0); glDisable(0x0b71);
    object = program(VS_VARY, "precision highp float; varying vec4 v; uniform sampler2D t;"
                              "void main(){ gl_FragColor = vec4(texture2D(t, v.xy).r, 0.0, 0.0, 1.0); }");
    glBindTexture(0x0de1, depth); sampler(object); draw_quad();
}
static void draw_fragdepth(void)
{
    /* The shader's depth is u; a red quad at 0.5 follows and passes where u > 0.5. */
    glClearColor(0.2f, 0.4f, 0.6f, 1); glClearDepthf(1); glClear(0x4100); glEnable(0x0b71); glDepthFunc(0x0201);
    program(VS_VARY, "#extension GL_EXT_frag_depth : enable\n"
            "precision highp float; varying vec4 v; void main(){ gl_FragColor = vec4(0.0, 1.0, 0.0, 1.0); gl_FragDepthEXT = v.x * 0.5 + 0.25; }");
    draw_quad(); flat(1, 0, 0, 1); note("draw"); glDrawArrays(5, 0, 4);
}
static void draw_vertextypes(void)
{
    /* Half-float positions; signed and unsigned 10-10-10-2 colours; signed bytes. */
    static const unsigned short at[] = { 0xbc00, 0xbc00, 0x3c00, 0xbc00, 0xbc00, 0x3c00, 0x3c00, 0x3c00 };
    static const unsigned packed[] = { 0, 1023u << 22, 1023u << 12, 1023u << 22 | 1023u << 12 };
    static const signed char small[] = { 0, 0, 127, 0,  0, 0, 127, 0,  0, 0, 127, 127,  0, 0, 127, 127 };
    draw_clear();
    program("attribute vec2 p; attribute vec4 a; attribute vec4 f; varying vec4 v;"
            "void main(){ gl_Position = vec4(p, 0.0, 1.0); v = vec4(a.xy, f.z, 1.0 - 0.5 * f.w); }", FS_VARY);
    glVertexAttribPointer(0, 2, 0x8d61, 0, 0, at); glEnableVertexAttribArray(0);
    glVertexAttribPointer(1, 4, 0x8df6, 1, 0, packed); glEnableVertexAttribArray(1);
    glVertexAttribPointer(2, 4, 0x1400, 1, 0, small); glEnableVertexAttribArray(2);
    gl_check("vertex types"); note("draw"); glDrawArrays(5, 0, 4);
}
static void draw_moreformats(void)
{
    /* BGRA bytes, 2-10-10-10 and a 16-colour palette, 4x4 texels each. */
    static unsigned char bgra[64], palette[16 * 3 + 8];
    static unsigned ten[16];
    draw_clear(); unsigned object = program(VS_VARY, FS_TEX);
    for (unsigned n = 0; n < 16; n++) {
        bgra[n * 4] = (unsigned char)(n * 17); bgra[n * 4 + 1] = 40;
        bgra[n * 4 + 2] = (unsigned char)(255 - n * 17); bgra[n * 4 + 3] = (unsigned char)(n % 4 * 85);
        ten[n] = (n * 68) | (1023 - n * 68) << 10 | (n % 4 * 341) << 20 | (n / 4) << 30;
        palette[n * 3] = (unsigned char)(n * 11); palette[n * 3 + 1] = (unsigned char)(n * 5); palette[n * 3 + 2] = (unsigned char)(255 - n);
    }
    for (unsigned n = 0; n < 8; n++) palette[48 + n] = (unsigned char)((n * 2) << 4 | (n * 2 + 1));
    for (int kind = 0; kind < 3; kind++) {
        texture(0x0de1, 0x2600, 0x812f, 0x812f);
        if (kind == 0) glTexImage2D(0x0de1, 0, 0x80e1, 4, 4, 0, 0x80e1, 0x1401, bgra);
        else if (kind == 1) glTexImage2D(0x0de1, 0, 0x1908, 4, 4, 0, 0x1908, 0x8368, ten);
        else glCompressedTexImage2D(0x0de1, 0, 0x8b90, 4, 4, 0, sizeof palette, palette);
        sampler(object); glViewport(kind * 16, 0, 16, height); draw_quad(); glFinish();
    }
}
static void draw_multitarget(void)
{
    /* Four samples in a texture, resolved by the library when it is read. */
    void (*attach)(unsigned, unsigned, unsigned, unsigned, int, int);
    unsigned name = texture(0x0de1, 0x2600, 0x812f, 0x812f), frame = 0, object;
    void *symbol = extension("glFramebufferTexture2DMultisampleEXT");
    memcpy(&attach, &symbol, sizeof attach);
    glTexImage2D(0x0de1, 0, 0x1908, 64, 48, 0, 0x1908, 0x1401, NULL);
    glGenFramebuffers(1, &frame); glBindFramebuffer(0x8d40, frame);
    attach(0x8d40, 0x8ce0, 0x0de1, name, 0, 4); gl_check("attach");
    if (glCheckFramebufferStatus(0x8d40) != 0x8cd5) failure("framebuffer", glCheckFramebufferStatus(0x8d40));
    draw_triangle(); gl_check("target");
    glBindFramebuffer(0x8d40, 0);
    object = program(VS_VARY, FS_TEX); sampler(object); draw_quad();
}
static void draw_direct(int kind)
{
    /* A video picture written straight into GPU memory: planes from the library. */
    void (*map)(unsigned, int, int, unsigned, void **), (*done)(unsigned);
    void *planes[4] = { 0 }, *symbol = extension("glTexDirectVIV");
    unsigned object, y, x;
    memcpy(&map, &symbol, sizeof map);
    symbol = extension("glTexDirectInvalidateVIV"); memcpy(&done, &symbol, sizeof done);
    draw_clear(); texture(0x0de1, 0x2600, 0x812f, 0x812f);
    map(0x0de1, 64, 48, 0x8fc0u + (unsigned)kind, planes); gl_check("direct");
    if (!planes[0]) failure("direct planes", 0);
    for (y = 0; y < 48; y++) for (x = 0; x < 64; x++) {
        unsigned luma = 16 + x * 3, u = 64 + (x / 16) * 32, v = 64 + (y / 16) * 48;
        unsigned char *line = (unsigned char *)planes[0] + y * 64 * (kind >= 2 ? 2 : 1);
        if (kind < 2) {
            line[x] = (unsigned char)luma;
            if (!(x & 1) && !(y & 1)) {
                if (kind == 1) {
                    ((unsigned char *)planes[1])[y / 2 * 64 + x] = (unsigned char)u;
                    ((unsigned char *)planes[1])[y / 2 * 64 + x + 1] = (unsigned char)v;
                } else {            /* YV12: V before U */
                    ((unsigned char *)planes[1])[y / 2 * 32 + x / 2] = (unsigned char)v;
                    ((unsigned char *)planes[2])[y / 2 * 32 + x / 2] = (unsigned char)u;
                }
            }
        } else {
            line[x * 2 + (kind == 3)] = (unsigned char)luma;
            line[x * 2 + (kind == 2)] = (unsigned char)(x & 1 ? v : u);
        }
    }
    done(0x0de1); gl_check("invalidate");
    object = program(VS_VARY, FS_TEX); sampler(object); draw_quad();
}
static void draw_yv12(void) { draw_direct(0); }
static void draw_nv12(void) { draw_direct(1); }
static void draw_yuy2(void) { draw_direct(2); }
static void draw_uyvy(void) { draw_direct(3); }
static void draw_cubemip(void)
{
    /* The middle half of the +X face, 8 of 16 texels over 4x4 pixels: level 1. */
    static const float way[] = { 1, 0.5f, 0.5f, 1,  1, 0.5f, -0.5f, 1,  1, -0.5f, 0.5f, 1,  1, -0.5f, -0.5f, 1 };
    draw_clear(); texture(0x8513, 0x2700, 0x812f, 0x812f);
    for (unsigned face = 0; face < 6; face++) solid_levels(0x8515 + face, 16);
    unsigned object = program(VS_VARY, "precision mediump float; varying vec4 v; uniform samplerCube t;"
                                       "void main(){ gl_FragColor = textureCube(t, v.xyz); }");
    sampler(object); glViewport(0, 0, 4, 4); attribute(0, 4, quad); attribute(1, 4, way); note("draw"); glDrawArrays(5, 0, 4);
}
static void draw_fragcoord(void)
{
    draw_clear();
    program(VS_PLAIN, "precision highp float; void main(){"
            "gl_FragColor = vec4(gl_FragCoord.xy / 64.0, gl_FrontFacing ? 1.0 : 0.25, gl_FragCoord.z + 0.25); }");
    attribute(0, 4, pair); note("draw"); glDrawArrays(4, 0, 6);
}
static void draw_functions(void)
{
    /* Eight strips, one function each; x is u and y is v. */
    draw_clear();
    program(VS_VARY, "precision highp float; varying vec4 v; void main(){"
            "float u = v.x, w = v.y, n = floor(w * 8.0), r;"
            "if (n < 1.0) r = pow(u, 2.5); else if (n < 2.0) r = exp(-3.0 * u);"
            "else if (n < 3.0) r = atan(u * 2.0 - 1.0, 0.5) / 3.2 + 0.5; else if (n < 4.0) r = mod(u * 5.0, 1.5) / 1.5;"
            "else if (n < 5.0) r = smoothstep(0.2, 0.7, u); else if (n < 6.0) r = normalize(vec3(u, 0.3, 0.2)).x;"
            "else if (n < 7.0) r = acos(u * 0.7) / 1.6; else r = log2(1.0 + u);"
            "gl_FragColor = vec4(r, reflect(vec2(u, -0.5), vec2(0.0, 1.0)).x, inversesqrt(1.0 + u), 1.0); }");
    draw_quad();
}
static void draw_vertextexture(void)
{
    /* The height of each corner comes from a texture read in the vertex shader. */
    static const unsigned char heights[] = { 0, 0, 0, 255,  0, 0, 0, 255,  255, 0, 0, 255,  0, 255, 0, 255 };
    static const float at[] = { 0.25f, 0.25f, 0, 1,  0.75f, 0.25f, 0, 1,  0.25f, 0.75f, 0, 1,  0.75f, 0.75f, 0, 1 };
    draw_clear();
    unsigned object = program("attribute vec4 p; attribute vec4 a; varying vec4 v; uniform sampler2D t;"
                              "void main(){ gl_Position = p; v = texture2DLod(t, a.xy, 0.0); }", FS_VARY);
    texture(0x0de1, 0x2600, 0x812f, 0x812f);
    glTexImage2D(0x0de1, 0, 0x1908, 2, 2, 0, 0x1908, 0x1401, heights); sampler(object);
    attribute(0, 4, quad); attribute(1, 4, at); note("draw"); glDrawArrays(5, 0, 4);
}
static void draw_samplers(void)
{
    /* Four units; a sampler array indexed by a loop counter. */
    static const int units[4] = { 0, 1, 2, 3 };
    draw_clear();
    unsigned object = program(VS_VARY, "precision mediump float; varying vec4 v; uniform sampler2D t[4];"
                              "void main(){ vec4 s = vec4(0.0); for (int i = 0; i < 4; i++) s += texture2D(t[i], v.xy) * 0.25; gl_FragColor = s; }");
    for (unsigned n = 0; n < 4; n++) {
        static unsigned char texels[4][16 * 4];
        for (unsigned i = 0; i < 16; i++) for (unsigned k = 0; k < 4; k++)
            texels[n][i * 4 + k] = (unsigned char)(k == 3 || k == n % 3 ? 255 : i * 16);
        glActiveTexture(0x84c0 + n); texture(0x0de1, 0x2600, 0x812f, 0x812f);
        glTexImage2D(0x0de1, 0, 0x1908, 4, 4, 0, 0x1908, 0x1401, texels[n]);
    }
    glUniform1iv(glGetUniformLocation(object, "t"), 4, units); gl_check("units"); draw_quad();
}
static void draw_lineindex(void)
{
    static const unsigned char order[] = { 0, 1, 1, 2 };
    static const float ends[] = { 10.5f, 10.5f, 50.5f, 10.5f, 50.5f, 40.5f };
    static float at[12];
    for (unsigned i = 0; i < 3; i++) pixels(at + i * 4, ends[i * 2], ends[i * 2 + 1]);
    draw_clear(); flat(1, 1, 1, 1); attribute(0, 4, at); note("draw");
    glDrawElements(1, 4, 0x1401, order); gl_check("lines");
    glDrawElements(2, 3, 0x1401, order + 1); gl_check("loop");
}

/* ---- Fourth group: the original OpenVG 1.1 and OpenGL ES 1.1 libraries ---- */
enum { API_GLES2, API_VG, API_GLES1, API_2D };
#define VG_API(X) \
    X(vgGetError, unsigned, (void)) \
    X(vgSeti, void, (unsigned, int)) \
    X(vgSetf, void, (unsigned, float)) \
    X(vgSetfv, void, (unsigned, int, const float *)) \
    X(vgSetiv, void, (unsigned, int, const int *)) \
    X(vgClear, void, (int, int, int, int)) \
    X(vgFinish, void, (void)) \
    X(vgReadPixels, void, (void *, int, unsigned, int, int, int, int)) \
    X(vgLoadIdentity, void, (void)) \
    X(vgTranslate, void, (float, float)) \
    X(vgScale, void, (float, float)) \
    X(vgCreatePath, unsigned, (int, unsigned, float, float, int, int, unsigned)) \
    X(vgAppendPathData, void, (unsigned, int, const unsigned char *, const void *)) \
    X(vgDrawPath, void, (unsigned, unsigned)) \
    X(vgCreatePaint, unsigned, (void)) \
    X(vgSetPaint, void, (unsigned, unsigned)) \
    X(vgSetParameteri, void, (unsigned, int, int)) \
    X(vgSetParameterfv, void, (unsigned, int, int, const float *)) \
    X(vgCreateImage, unsigned, (unsigned, int, int, unsigned)) \
    X(vgImageSubData, void, (unsigned, const void *, int, unsigned, int, int, int, int)) \
    X(vgDrawImage, void, (unsigned)) \
    X(vgGetString, const char *, (unsigned))
VG_API(DECLARE)
#define GL1_API(X) \
    X(glMatrixMode, void, (unsigned)) \
    X(glLoadIdentity, void, (void)) \
    X(glRotatef, void, (float, float, float, float)) \
    X(glEnableClientState, void, (unsigned)) \
    X(glVertexPointer, void, (int, unsigned, int, const void *)) \
    X(glColorPointer, void, (int, unsigned, int, const void *)) \
    X(glTexCoordPointer, void, (int, unsigned, int, const void *)) \
    X(glColor4f, void, (float, float, float, float)) \
    X(glAlphaFunc, void, (unsigned, float)) \
    X(glTexEnvi, void, (unsigned, unsigned, int)) \
    X(glFogf, void, (unsigned, float)) \
    X(glFogfv, void, (unsigned, const float *))
GL1_API(DECLARE)

static void bind_second(int api)
{
    void *library = dlopen(api == API_VG ? "libOpenVG.so" : "libGLESv1_CM.so.1", RTLD_NOW | RTLD_GLOBAL);
    if (!library) { printf("DLOPEN %s\n", dlerror()); failure("dlopen second API", (unsigned)api); }
    if (api == API_VG) { VG_API(BIND_GL) return; }
    /* The calls that both versions of OpenGL ES share. */
#define BIND(name) bind_symbol(library, #name, &name);
    BIND(glGetString) BIND(glGetError) BIND(glViewport) BIND(glClearColor) BIND(glClear) BIND(glFinish)
    BIND(glReadPixels) BIND(glEnable) BIND(glDrawArrays) BIND(glGenTextures) BIND(glBindTexture)
    BIND(glTexParameteri) BIND(glTexImage2D) BIND(glPixelStorei)
    GL1_API(BIND_GL)
}

static void vg_start(void)
{
    static const float back[] = { 0.2f, 0.4f, 0.6f, 1 };
    vgSetfv(0x1121, 4, back); vgClear(0, 0, width, height);
    vgSeti(0x1103, 0x1200);                 /* no antialiasing */
    vgSeti(0x1104, 0x2000);                 /* replace */
    if (vgGetError()) failure("vg start", 0);
}
static unsigned vg_path(const unsigned char *segments, int count, const float *data)
{
    unsigned path = vgCreatePath(0, 3, 1, 0, 0, 0, 0xfff);
    vgAppendPathData(path, count, segments, data);
    if (!path || vgGetError()) failure("vg path", path);
    return path;
}
static void vg_color(unsigned modes, float r, float g, float b, float a)
{
    const float color[] = { r, g, b, a };
    unsigned paint = vgCreatePaint();
    vgSetParameteri(paint, 0x1a00, 0x1b00); vgSetParameterfv(paint, 0x1a01, 4, color); vgSetPaint(paint, modes);
}
static void draw_vgpath(void)
{
    /* A frame with a hole (even-odd), a circle of four curves, and a wide stroke. */
    static const unsigned char frame[] = { 2, 4, 4, 4, 0, 2, 4, 4, 4, 0 }, circle[] = { 2, 12, 12, 12, 12, 0 }, line[] = { 2, 4 };
    static const float frame_at[] = { 4, 4, 28, 4, 28, 28, 4, 28,  10, 10, 22, 10, 22, 22, 10, 22 };
    static const float circle_at[] = { 58, 16,  58, 21.523f, 53.523f, 26, 48, 26,  42.477f, 26, 38, 21.523f, 38, 16,
                                       38, 10.477f, 42.477f, 6, 48, 6,  53.523f, 6, 58, 10.477f, 58, 16 };
    static const float line_at[] = { 8, 40, 56, 40 };
    vg_start(); vgSeti(0x1101, 0x1900);
    vg_color(2, 1, 0, 0, 1); note("draw"); vgDrawPath(vg_path(frame, 10, frame_at), 2);
    vg_color(2, 0, 1, 0, 1); note("draw"); vgDrawPath(vg_path(circle, 6, circle_at), 2);
    vg_color(1, 1, 1, 0, 1); vgSetf(0x1110, 6); note("draw"); vgDrawPath(vg_path(line, 2, line_at), 1);
}
static void draw_vggradient(void)
{
    static const unsigned char box[] = { 2, 4, 4, 4, 0 };
    static const float all[] = { 0, 0, 64, 0, 64, 48, 0, 48 }, axis[] = { 0, 0, 64, 0 };
    static const float stops[] = { 0, 1, 0, 0, 1,  0.5f, 0, 1, 0, 1,  1, 0, 0, 1, 1 };
    unsigned paint;
    vg_start(); paint = vgCreatePaint();
    vgSetParameteri(paint, 0x1a00, 0x1b01); vgSetParameterfv(paint, 0x1a04, 4, axis);
    vgSetParameterfv(paint, 0x1a03, 15, stops); vgSetPaint(paint, 2);
    note("draw"); vgDrawPath(vg_path(box, 5, all), 2);
}
static void draw_vgimage(void)
{
    /* The 16x16 picture at three times its size, half see-through, and scissored. */
    static unsigned char texels[16 * 16 * 4];
    static const int window[] = { 8, 8, 48, 32 };
    unsigned image;
    for (unsigned y = 0; y < 16; y++) for (unsigned x = 0; x < 16; x++) {
        unsigned char *t = texels + (y * 16 + x) * 4;
        t[0] = (unsigned char)(x * 17); t[1] = (unsigned char)(y * 17); t[2] = (unsigned char)((x ^ y) * 17); t[3] = 128;
    }
    vg_start(); image = vgCreateImage(0xc1, 16, 16, 1);
    vgImageSubData(image, texels, 64, 0xc1, 0, 0, 16, 16);
    vgSeti(0x1102, 1); vgSeti(0x1100, 0x1401); vgLoadIdentity(); vgTranslate(8, 0); vgScale(3, 3);
    vgSetiv(0x1106, 4, window); vgSeti(0x1131, 1); vgSeti(0x1104, 0x2001);
    note("draw"); vgDrawImage(image); vgSeti(0x1131, 0);
}
static void draw_gl1color(void)
{
    /* The coloured triangle turned by 90 degrees; alpha below 0.5 is dropped. */
    static const float faded[] = { 1, 0, 0, 1,  0, 1, 0, 1,  0, 0, 1, 0 };
    draw_clear(); glMatrixMode(0x1700); glLoadIdentity(); glRotatef(90, 0, 0, 1);
    glEnable(0x0bc0); glAlphaFunc(0x0204, 0.5f);
    glEnableClientState(0x8074); glVertexPointer(4, 0x1406, 0, triangle);
    glEnableClientState(0x8076); glColorPointer(4, 0x1406, 0, faded);
    note("draw"); glDrawArrays(4, 0, 3);
}
static void draw_gl1texture(void)
{
    /* Picture times colour, then linear fog towards green over the depth. */
    static const float far[] = { -1, -1, 0, 1,  1, -1, 0, 1,  -1, 1, 0, 1,  1, 1, 0, 1 }, green[] = { 0, 1, 0, 1 };
    static const float at[] = { 0, 0, 1, 0, 0, 1, 1, 1 };
    draw_clear(); texture(0x0de1, 0x2600, 0x812f, 0x812f); ramp(); glEnable(0x0de1);
    glTexEnvi(0x2300, 0x2200, 0x2100); glColor4f(1, 0.5f, 0.25f, 1);
    glEnable(0x0b60); glFogf(0x0b65, 0x2601); glFogfv(0x0b66, green); glFogf(0x0b63, -1); glFogf(0x0b64, 3);
    glEnableClientState(0x8074); glVertexPointer(4, 0x1406, 0, far);
    glEnableClientState(0x8078); glTexCoordPointer(2, 0x1406, 0, at);
    note("draw"); glDrawArrays(5, 0, 4);
}

/* ---- Fifth group: the 2D core through the original libGAL ---- */
typedef struct Box { int left, top, right, bottom; } Box;
#define GAL_API(X) \
    X(gcoOS_Construct, int, (void *, Handle *)) \
    X(gcoHAL_Construct, int, (void *, Handle, Handle *)) \
    X(gcoHAL_SetHardwareType, int, (Handle, int)) \
    X(gcoHAL_Get2DEngine, int, (Handle, Handle *)) \
    X(gcoHAL_Commit, int, (Handle, int)) \
    X(gcoSURF_Construct, int, (Handle, unsigned, unsigned, unsigned, int, int, int, Handle *)) \
    X(gcoSURF_GetAlignedSize, int, (Handle, unsigned *, unsigned *, int *)) \
    X(gcoSURF_Lock, int, (Handle, unsigned *, void **)) \
    X(gcoSURF_CPUCacheOperation, int, (Handle, int)) \
    X(gco2D_SetGenericSource, int, (Handle, unsigned *, unsigned, unsigned *, unsigned, int, int, int, unsigned, unsigned)) \
    X(gco2D_SetGenericTarget, int, (Handle, unsigned *, unsigned, unsigned *, unsigned, int, int, int, unsigned, unsigned)) \
    X(gco2D_SetSource, int, (Handle, Box *)) \
    X(gco2D_SetClipping, int, (Handle, Box *)) \
    X(gco2D_DisableAlphaBlend, int, (Handle)) \
    X(gco2D_Blit, int, (Handle, unsigned, Box *, unsigned char, unsigned char, int)) \
    X(gco2D_StretchBlit, int, (Handle, unsigned, Box *, unsigned char, unsigned char, int)) \
    X(gco2D_SetStretchRectFactors, int, (Handle, Box *, Box *)) \
    X(gco2D_SetBitBlitMirror, int, (Handle, int, int)) \
    X(gco2D_LoadSolidBrush, int, (Handle, int, unsigned, unsigned, unsigned long long)) \
    X(gco2D_SetTransparencyAdvanced, int, (Handle, int, int, int)) \
    X(gco2D_SetSourceColorKeyAdvanced, int, (Handle, unsigned)) \
    X(gco2D_SetSourceColorKeyRangeAdvanced, int, (Handle, unsigned, unsigned)) \
    X(gco2D_SetTargetColorKeyAdvanced, int, (Handle, unsigned)) \
    X(gco2D_SetKernelSize, int, (Handle, unsigned char, unsigned char)) \
    X(gco2D_SetFilterType, int, (Handle, int)) \
    X(gco2D_FilterBlitEx, int, (Handle, unsigned, unsigned, unsigned, unsigned, unsigned, unsigned, int, int, unsigned, unsigned, \
                                Box *, unsigned, unsigned, int, int, unsigned, unsigned, Box *, Box *)) \
    X(gco2D_Flush, int, (Handle))
GAL_API(DECLARE)
enum { ARGB8888 = 212, YUY2 = 500, UYVY = 501, YV12 = 502, I420 = 503, NV12 = 504, NV21 = 505 };
typedef struct Plane { Handle object; unsigned address[3], stride; unsigned char *memory; int format; unsigned width, height; } Plane;
static Handle hal, engine;
static Plane screen, picture;

static void ok(int status, const char *what) { if (status < 0) failure(what, (unsigned)status); }
static Plane plane(unsigned w, unsigned h, int format)
{
    Plane p = { .format = format };
    void *memory[3] = { 0 };
    int stride = 0;
    ok(gcoSURF_Construct(hal, w, h, 1, 6, format, 1, &p.object), "surface");
    ok(gcoSURF_GetAlignedSize(p.object, &p.width, &p.height, &stride), "surface size");
    ok(gcoSURF_Lock(p.object, p.address, memory), "surface lock");
    p.stride = (unsigned)stride; p.memory = memory[0];
    return p;
}
static void word(Plane *p, unsigned x, unsigned y, unsigned value)
{ memcpy(p->memory + y * p->stride + x * 4, &value, 4); }
static void bind_2d(void)
{
    void *library = dlopen("libGAL.so", RTLD_NOW | RTLD_GLOBAL);
    Handle os = NULL;
    if (!library) { printf("DLOPEN %s\n", dlerror()); failure("dlopen libGAL", 0); }
    GAL_API(BIND_GL)
    ok(gcoOS_Construct(NULL, &os), "os"); ok(gcoHAL_Construct(NULL, os, &hal), "hal");
    ok(gcoHAL_SetHardwareType(hal, 2), "hardware type"); ok(gcoHAL_Get2DEngine(hal, &engine), "2D engine");
    screen = plane(WIDTH, HEIGHT, ARGB8888); picture = plane(16, 16, ARGB8888);
    for (unsigned y = 0; y < HEIGHT; y++) for (unsigned x = 0; x < WIDTH; x++) word(&screen, x, y, 0xff336699);
    for (unsigned y = 0; y < 16; y++) for (unsigned x = 0; x < 16; x++)
        word(&picture, x, y, 0xff000000u | (x * 17) << 16 | (y * 17) << 8 | (x ^ y) * 17);
    ok(gcoSURF_CPUCacheOperation(screen.object, 3), "flush"); ok(gcoSURF_CPUCacheOperation(picture.object, 1), "clean");
}
static void source(Plane *p, int rotation, int left, int top, int right, int bottom)
{
    Box box = { left, top, right, bottom };
    ok(gco2D_SetGenericSource(engine, p->address, 1, &p->stride, 1, 0, p->format, rotation, p->width, p->height), "source");
    ok(gco2D_SetSource(engine, &box), "source box");
}
static void target(int rotation)
{
    Box all = { 0, 0, rotation & 1 ? HEIGHT : WIDTH, rotation & 1 ? WIDTH : HEIGHT };
    ok(gco2D_SetGenericTarget(engine, screen.address, 1, &screen.stride, 1, 0, ARGB8888, rotation, screen.width, screen.height), "target");
    ok(gco2D_SetClipping(engine, &all), "clip"); ok(gco2D_DisableAlphaBlend(engine), "no blend");
}
/* The high byte is the operation for transparent pixels. */
static void blit(int left, int top, int right, int bottom, unsigned rop)
{
    Box box = { left, top, right, bottom };
    note("draw");
    ok(gco2D_Blit(engine, 1, &box, (unsigned char)rop, (unsigned char)(rop >> 8 ? rop >> 8 : rop), ARGB8888), "blit");
}
static void draw_2dcopy(void) { target(0); source(&picture, 0, 0, 0, 16, 16); blit(5, 7, 21, 23, 0xcc); }
static void draw_2dmirror(void)
{
    target(0); source(&picture, 0, 0, 0, 16, 16);
    for (int i = 0; i < 4; i++) {
        ok(gco2D_SetBitBlitMirror(engine, i & 1, i >> 1), "mirror"); blit(i * 16, 8, i * 16 + 16, 24, 0xcc);
    }
}
static void draw_2drotate(void)
{
    /* Top: a 12x8 piece of the picture read through each rotation. */
    target(0);
    for (int i = 0; i < 4; i++) { source(&picture, i, 2, 3, 14, 11); blit(i * 16, 4, i * 16 + 12, 12, 0xcc); }
    ok(gcoHAL_Commit(hal, 1), "commit");
    /* The same piece written through each rotation of the target. */
    source(&picture, 0, 2, 3, 14, 11);
    target(1); blit(4, 34, 16, 42, 0xcc); target(2); blit(4, 6, 16, 14, 0xcc); target(3); blit(30, 50, 42, 58, 0xcc);
}
static void draw_2drop(void)
{
    static const unsigned char rops[8] = { 0x66, 0x55, 0x88, 0xee, 0x33, 0x5a, 0xb8, 0xf0 };
    target(0); source(&picture, 0, 0, 0, 16, 16);
    ok(gco2D_LoadSolidBrush(engine, ARGB8888, 0, 0xff0ff05a, ~0ull), "brush");
    for (int i = 0; i < 8; i++) blit(i % 4 * 16, i / 4 * 20, i % 4 * 16 + 16, i / 4 * 20 + 16, rops[i]);
}
static void draw_2dkey(void)
{
    /* Texels of one colour are left out; then a range. */
    target(0); source(&picture, 0, 0, 0, 16, 16);
    ok(gco2D_SetSourceColorKeyAdvanced(engine, 0xff000000u | 3 * 17 << 16 | 3 * 17 << 8), "key");
    ok(gco2D_SetTransparencyAdvanced(engine, 1, 0, 0), "transparency"); blit(0, 0, 16, 16, 0xaacc);
    ok(gco2D_SetSourceColorKeyRangeAdvanced(engine, 0xff000000u, 0xff88ffffu), "range"); blit(20, 0, 36, 16, 0xaacc);
    /* Transparent pixels can have an operation of their own: here the inverse. */
    blit(40, 0, 56, 16, 0x55cc);
}
static void draw_2dtargetkey(void)
{
    target(0); source(&picture, 0, 0, 0, 16, 16);
    ok(gco2D_SetTransparencyAdvanced(engine, 0, 1, 0), "transparency");
    ok(gco2D_SetTargetColorKeyAdvanced(engine, 0xff336699u), "target key"); blit(8, 8, 24, 24, 0xaacc);
}
static void draw_2dstretch(void)
{
    Box from = { 0, 0, 16, 16 }, to = { 8, 0, 56, 48 };
    target(0); source(&picture, 0, 0, 0, 16, 16);
    ok(gco2D_SetStretchRectFactors(engine, &from, &to), "factors"); note("draw");
    ok(gco2D_StretchBlit(engine, 1, &to, 0xcc, 0xcc, ARGB8888), "stretch");
}
static void draw_2doverlap(void)
{
    /* The picture, then that copy moved by (3, 2) and by (-3, -2) over itself. */
    target(0); source(&picture, 0, 0, 0, 16, 16); blit(4, 4, 20, 20, 0xcc); blit(36, 20, 52, 36, 0xcc);
    ok(gco2D_Flush(engine), "flush"); ok(gcoHAL_Commit(hal, 1), "commit");
    source(&screen, 0, 4, 4, 20, 20); blit(7, 6, 23, 22, 0xcc);
    source(&screen, 0, 36, 20, 52, 36); blit(33, 18, 49, 34, 0xcc);
}
/* A YUV picture of width w, scaled to the whole screen. */
static void draw_2dfilm(int format, unsigned w, unsigned h)
{
    Plane film = plane(w, h, format);
    int planar = format == YV12 || format == I420, second = format == YV12 || format == NV21;
    unsigned chroma = film.stride * film.height, stride = planar ? film.stride / 2 : film.stride;
    unsigned plane2 = chroma + film.height / 2 * stride;
    unsigned u = planar && second ? plane2 : chroma, v = planar && !second ? plane2 : chroma;
    Box from = { 0, 0, (int)w, (int)h }, all = { 0, 0, WIDTH, HEIGHT };
    for (unsigned y = 0; y < h; y++) for (unsigned x = 0; x < w; x++) {
        unsigned char luma = (unsigned char)(16 + x * 3 * WIDTH / w);
        unsigned char cb = (unsigned char)(w < WIDTH ? 90 : 64 + x / 16 * 32), cr = (unsigned char)(w < WIDTH ? 160 : 64 + y / 16 * 48);
        if (format == YUY2 || format == UYVY) {
            film.memory[y * film.stride + x * 2 + (format == UYVY)] = luma;
            film.memory[y * film.stride + x * 2 + (format == YUY2)] = x & 1 ? cr : cb;
            continue;
        }
        film.memory[y * film.stride + x] = luma;
        if (x & 1 || y & 1) continue;
        film.memory[u + y / 2 * stride + (planar ? x / 2 : x + second)] = cb;
        film.memory[v + y / 2 * stride + (planar ? x / 2 : x + !second)] = cr;
    }
    ok(gcoSURF_CPUCacheOperation(film.object, 1), "clean");
    target(0);
    /* The original library sends YUV pictures through the filter only. */
    ok(gco2D_SetKernelSize(engine, 9, 9), "kernel"); ok(gco2D_SetFilterType(engine, 0), "filter"); note("draw");
    ok(gco2D_FilterBlitEx(engine, film.address[0], film.stride, film.address[0] + u, stride, film.address[0] + v, stride,
                          format, 0, film.width, film.height, &from, screen.address[0], screen.stride, ARGB8888, 0,
                          screen.width, screen.height, &all, &all), "filter blit");
}
static void draw_2dyuv(int format) { draw_2dfilm(format, WIDTH, HEIGHT); }
static void draw_2di420(void) { draw_2dyuv(I420); }
static void draw_2dnv21(void) { draw_2dyuv(NV21); }
static void draw_2dscale(void) { draw_2dfilm(NV12, WIDTH / 2, HEIGHT / 2); }
static void draw_2dyv12(void) { draw_2dyuv(YV12); }
static void draw_2dyuy2(void) { draw_2dyuv(YUY2); }
static void draw_2duyvy(void) { draw_2dyuv(UYVY); }
static void draw_2dnv12(void) { draw_2dyuv(NV12); }

static const struct { const char *name; void (*draw)(void); } stages[] = {
    {"info", draw_info}, {"clear", draw_clear}, {"scissor", draw_scissor},
    {"triangle", draw_triangle}, {"varying", draw_varying}, {"indexed", draw_indexed},
    {"blend", draw_blend}, {"depth", draw_depth}, {"texture", draw_texture},
    {"linear", draw_linear}, {"math", draw_math},
    {"perspective", draw_perspective}, {"cull", draw_cull}, {"frontface", draw_frontface},
    {"stencil", draw_stencil},
    {"mipmap", draw_mipmap}, {"rgb565", draw_rgb565}, {"large", draw_indexed},
    {"points", draw_points}, {"lines", draw_lines}, {"cube", draw_cube}, {"fbo", draw_fbo},
    {"dither", draw_dither}, {"nodither", draw_nodither}, {"formats", draw_formats}, {"wrap", draw_wrap},
    {"trilinear", draw_trilinear}, {"genmip", draw_genmip}, {"etc1", draw_etc1}, {"npot", draw_npot},
    {"subimage", draw_subimage}, {"indices", draw_indices}, {"blendmodes", draw_blendmodes},
    {"mask", draw_mask}, {"offset", draw_offset}, {"loops", draw_loops}, {"derivative", draw_derivative},
    {"attributes", draw_attributes}, {"msaa", draw_triangle},
    {"anisotropic", draw_anisotropic}, {"border", draw_border}, {"depthtexture", draw_depthtexture},
    {"fragdepth", draw_fragdepth}, {"vertextypes", draw_vertextypes}, {"moreformats", draw_moreformats},
    {"multitarget", draw_multitarget}, {"yv12", draw_yv12}, {"nv12", draw_nv12}, {"yuy2", draw_yuy2}, {"uyvy", draw_uyvy},
    {"cubemip", draw_cubemip}, {"fragcoord", draw_fragcoord}, {"functions", draw_functions},
    {"vertextexture", draw_vertextexture}, {"samplers", draw_samplers}, {"lineindex", draw_lineindex},
    {"vgpath", draw_vgpath}, {"vggradient", draw_vggradient}, {"vgimage", draw_vgimage},
    {"gl1color", draw_gl1color}, {"gl1texture", draw_gl1texture},
    {"2dcopy", draw_2dcopy}, {"2dmirror", draw_2dmirror}, {"2drotate", draw_2drotate}, {"2drop", draw_2drop},
    {"2dkey", draw_2dkey}, {"2dstretch", draw_2dstretch}, {"2doverlap", draw_2doverlap},
    {"2dyv12", draw_2dyv12}, {"2dyuy2", draw_2dyuy2}, {"2duyvy", draw_2duyvy}, {"2dnv12", draw_2dnv12}, {"2di420", draw_2di420}, {"2dnv21", draw_2dnv21},
    {"2dscale", draw_2dscale}, {"2dtargetkey", draw_2dtargetkey},
};

static void readback(int api)
{
    static unsigned char pixels[LARGE_WIDTH * LARGE_HEIGHT * 4];
    static const char digit[] = "0123456789abcdef";
    static char line[LARGE_WIDTH * 8 + 1];
    memset(pixels, 0xa5, sizeof pixels);
    note("readback");
    if (api == API_2D) {                    /* first line at the top, ARGB words */
        for (int i = 0; i < WIDTH * HEIGHT; i++) {
            const unsigned char *p = screen.memory + (unsigned)i / WIDTH * screen.stride + (unsigned)i % WIDTH * 4;
            pixels[i * 4] = p[2]; pixels[i * 4 + 1] = p[1]; pixels[i * 4 + 2] = p[0]; pixels[i * 4 + 3] = p[3];
        }
    } else if (api == API_VG) {
        vgReadPixels(pixels, width * 4, 0xc1, 0, 0, width, height);
        if (vgGetError()) failure("vgReadPixels", 0);
    } else {
        glPixelStorei(0x0d05, 1);
        glReadPixels(0, 0, width, height, 0x1908, 0x1401, pixels);
        gl_check("glReadPixels");
    }
    for (int y = 0; y < height; y += step) {        /* Every step-th pixel. */
        char *to = line;
        for (int x = 0; x < width; x += step) for (int i = 0; i < 4; i++) {
            unsigned value = pixels[(y * width + x) * 4 + i];
            *to++ = digit[value >> 4]; *to++ = digit[value & 15];
        }
        *to = 0;
        printf("ROW %d %s\n", y, line);
    }
    fflush(stdout);
}

int main(int argc, char **argv)
{
    static const int choose[21] = { 0x3033, 1, 0x3040, 4, 0x3024, 8, 0x3023, 8, 0x3022, 8,
                                  0x3021, 8, 0x3025, 16, 0x3026, 0, 0x3038 };
    static const int version[] = { 0x3098, 2, 0x3038 };
    Handle display, config = NULL, surface, context;
    static const int first[] = { 0x3098, 1, 0x3038 };
    int major = 0, minor = 0, count = 0, api;
    unsigned index = 0;
    const char *stage = argc > 1 ? argv[1] : "info";
    while (index < sizeof stages / sizeof stages[0] && strcmp(stages[index].name, stage)) index++;
    if (index == sizeof stages / sizeof stages[0]) failure("unknown stage", 0);
    if (!strcmp(stage, "large")) { width = LARGE_WIDTH; height = LARGE_HEIGHT; step = 7; }
    int attributes[21], size[] = { 0x3057, width, 0x3056, height, 0x3038 };
    memcpy(attributes, choose, sizeof attributes);
    if (!strcmp(stage, "stencil")) { attributes[13] = 24; attributes[15] = 8; }
    if (!strcmp(stage, "msaa")) {
        static const int four[] = { 0x3032, 1, 0x3031, 4, 0x3038 };
        memcpy(attributes + 16, four, sizeof four);
    }
    printf("GLES BEGIN stage=%s size=%dx%d step=%d\n", stage, width, height, step);
    api = !strncmp(stage, "vg", 2) ? API_VG : !strncmp(stage, "gl1", 3) ? API_GLES1 :
          !strncmp(stage, "2d", 2) ? API_2D : API_GLES2;
    if (api == API_2D) {
        printf("GLES BEGIN stage=%s size=%dx%d step=%d\n", stage, width, height, step);
        note("bind"); bind_2d(); stages[index].draw();
        note("flush"); ok(gco2D_Flush(engine), "flush"); ok(gcoHAL_Commit(hal, 1), "commit");
        ok(gcoSURF_CPUCacheOperation(screen.object, 2), "invalidate");
        readback(api);
        printf("GLES PASS stage=%s\n", stage); fflush(stdout);
        _exit(0);
    }
    if (api) attributes[3] = api == API_VG ? 2 : 1;
    note("dlopen"); bind_all(api);
    note("eglGetDisplay"); display = eglGetDisplay(NULL);
    if (!display) failure("eglGetDisplay", eglGetError());
    note("eglInitialize");
    if (!eglInitialize(display, &major, &minor)) failure("eglInitialize", eglGetError());
    printf("EGL %d.%d vendor=%s version=%s\n", major, minor,
           eglQueryString(display, 0x3053), eglQueryString(display, 0x3054));
    if (!eglBindAPI(api == API_VG ? 0x30a1 : 0x30a0)) failure("eglBindAPI", eglGetError());
    if (!eglChooseConfig(display, attributes, &config, 1, &count) || count < 1)
        failure("eglChooseConfig", eglGetError());
    note("eglCreatePbufferSurface");
    if (!(surface = eglCreatePbufferSurface(display, config, size))) failure("pbuffer", eglGetError());
    note("eglCreateContext");
    if (!(context = eglCreateContext(display, config, NULL, api == API_VG ? NULL : api ? first : version))) failure("context", eglGetError());
    note("eglMakeCurrent");
    if (!eglMakeCurrent(display, surface, surface, context)) failure("eglMakeCurrent", eglGetError());
    if (api == API_VG) {
        printf("GL vendor=%s renderer=%s version=%s\n", vgGetString(0x2300), vgGetString(0x2301), vgGetString(0x2302));
        stages[index].draw();
        if (vgGetError()) failure("draw", 0);
        note("vgFinish"); vgFinish();
        readback(api);
    } else {
        printf("GL vendor=%s renderer=%s version=%s\n", glGetString(0x1f00),
               glGetString(0x1f01), glGetString(0x1f02));
        glViewport(0, 0, width, height);
        stages[index].draw();
        gl_check("draw");
        if (index) {
            note("glFinish"); glFinish(); gl_check("glFinish");
            readback(api);
        }
    }
    note("release");
    if (!eglMakeCurrent(display, NULL, NULL, NULL)) failure("release", eglGetError());
    note("eglDestroyContext");
    if (!eglDestroyContext(display, context)) failure("eglDestroyContext", eglGetError());
    note("eglDestroySurface");
    if (!eglDestroySurface(display, surface)) failure("eglDestroySurface", eglGetError());
    /* No eglTerminate: with EGL_DEFAULT_DISPLAY and no native display the
     * original gcoOS_DeinitLocalDisplayInfo reads through a NULL pointer. */
    printf("GLES PASS stage=%s\n", stage);
    fflush(stdout);
    _exit(0);
}
