/* Optional Linux IPU scanout converter. Build separately so QEMU can also
 * run without EGL. Calls are serialized but can arrive on different threads.
 * Release the context after each frame. The CPU handles all error paths. */
#include <epoxy/egl.h>
#include <epoxy/gl.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static EGLDisplay display;
static EGLContext context;
static GLuint program, buffers[2];
static bool disabled;

static const char *shader =
    "#version 430\n"
    "layout(local_size_x=256) in;\n"
    "layout(std430,binding=0) readonly buffer Source {uint src[];};\n"
    "layout(std430,binding=1) writeonly buffer Target {uint dst[];};\n"
    "layout(location=0) uniform uint bpp;\n"
    "layout(location=1) uniform uint count;\n"
    "void main(){\n"
    " uint i=gl_GlobalInvocationID.x;\n"
    " if(i>=count) return;\n"
    " uint v;\n"
    " if(bpp==2u){\n"
    "  v=(src[i/2u]>>((i%2u)*16u))&65535u;\n"
    "  uint r=v>>11u,g=(v>>5u)&63u,b=v&31u;\n"
    "  v=((r*8u+r/4u)<<16u)|((g*4u+g/16u)<<8u)|(b*8u+b/4u);\n"
    " } else { v=src[i]; }\n"
    " dst[i]=v|0xff000000u;\n"
    "}\n";

static bool start(void)
{
    const EGLint config_attrs[] = { EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT,
                                    EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_NONE };
    const EGLint attrs[] = { EGL_CONTEXT_MAJOR_VERSION, 4, EGL_CONTEXT_MINOR_VERSION, 3, EGL_NONE };
    EGLConfig config;
    EGLint n;
    display = eglGetDisplay(EGL_DEFAULT_DISPLAY);
    if (!eglInitialize(display, NULL, NULL) || !eglBindAPI(EGL_OPENGL_API) ||
        !eglChooseConfig(display, config_attrs, &config, 1, &n) || !n)
        return false;
    context = eglCreateContext(display, config, EGL_NO_CONTEXT, attrs);
    return context != EGL_NO_CONTEXT;
}

static bool setup(void)
{
    const char *renderer = (const char *)glGetString(GL_RENDERER);
    if (!renderer || strstr(renderer, "llvmpipe") || strstr(renderer, "softpipe"))
        return false;
    program = glCreateShaderProgramv(GL_COMPUTE_SHADER, 1, &shader);
    GLint ok = GL_FALSE;
    glGetProgramiv(program, GL_LINK_STATUS, &ok);
    if (!ok) {
        char log[1024] = {0};
        glGetProgramInfoLog(program, sizeof(log), NULL, log);
        fprintf(stderr, "CMU GL shader: %s\n", log);
        return false;
    }
    glGenBuffers(2, buffers);
    glUseProgram(program);
    fprintf(stderr, "CMU IPU GL renderer: %s\n", renderer);
    return glGetError() == GL_NO_ERROR;
}

bool cmu_gl_convert(const uint8_t *src, uint32_t *dst, size_t pixels, unsigned bytes)
{
    if (disabled || pixels < 65536 || pixels > 1024 * 768 ||
        (bytes != 4 && (bytes != 2 || pixels % 2)))
        return false;
    if ((!context && !start()) ||
        !eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, context))
        goto fail;
    bool first = !program;
    if (first && !setup())
        goto release;
    glBindBufferBase(GL_SHADER_STORAGE_BUFFER, 0, buffers[0]);
    glBufferData(GL_SHADER_STORAGE_BUFFER, pixels * bytes, src, GL_STREAM_DRAW);
    glBindBufferBase(GL_SHADER_STORAGE_BUFFER, 1, buffers[1]);
    glBufferData(GL_SHADER_STORAGE_BUFFER, pixels * 4, NULL, GL_STREAM_READ);
    glUniform1ui(0, bytes);
    glUniform1ui(1, pixels);
    if (glGetError() != GL_NO_ERROR)
        goto release;
    glDispatchCompute((pixels + 255) / 256, 1, 1);
    glMemoryBarrier(GL_BUFFER_UPDATE_BARRIER_BIT);
    glGetBufferSubData(GL_SHADER_STORAGE_BUFFER, 0, pixels * 4, dst);
    if (glGetError() == GL_NO_ERROR) {
        eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        if (first)
            fprintf(stderr, "CMU IPU GL converted %zu pixels\n", pixels);
        return true;
    }
release:
    eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
fail:
    disabled = true;
    fprintf(stderr, "CMU IPU GL unavailable, using CPU scanout\n");
    return false;
}
