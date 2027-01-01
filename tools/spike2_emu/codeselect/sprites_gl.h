/* sprites_gl.h - sprite.h's list drawn by the graphics chip.  Included by each GL back end
 * after its own prototypes, with GLF(name) saying how it calls GL (Stern's libraries are
 * linked, JJP's are looked up).
 *
 * The fragment shader is the game's own sprite one, `spriteColor` and all: the emulator's
 * software GL (glraster.c) goes by that name. */
#ifndef GL_LINEAR
#define GL_LINEAR 0x2601
#endif
#ifndef GL_DYNAMIC_DRAW
#define GL_DYNAMIC_DRAW 0x88E8
#endif

static const char *SPR_VS =
    "#version 300 es\n"
    "layout (location = 0) in vec4 vertex; // <vec2 position, vec2 texCoords>\n"
    "out vec2 TexCoords;\n"
    "uniform mat4 projection;\n"
    "void main() {\n"
    "    TexCoords = vertex.zw;\n"
    "    gl_Position = projection * vec4(vertex.xy, 0.0, 1.0);\n"
    "}\n";
static const char *SPR_FS =
    "#version 300 es\n"
    "in highp vec2 TexCoords;\n"
    "out lowp vec4 color;\n"
    "uniform sampler2D image;\n"
    "uniform lowp vec4 spriteColor;\n"
    "void main() { color = spriteColor * texture(image, TexCoords); }\n";

/* the program and its quads, once.  `proj` is the back end's own canvas projection */
static int sprites_make(struct egl_stern *e, const float *proj)
{
    unsigned vs, fs;
    if (e->s_ok) return e->s_ok;
    vs = GLF(glCreateShader)(GL_VERTEX_SHADER);
    fs = GLF(glCreateShader)(GL_FRAGMENT_SHADER);
    GLF(glShaderSource)(vs, 1, &SPR_VS, 0);
    GLF(glCompileShader)(vs);
    GLF(glShaderSource)(fs, 1, &SPR_FS, 0);
    GLF(glCompileShader)(fs);
    e->sprog = GLF(glCreateProgram)();
    GLF(glAttachShader)(e->sprog, vs);
    GLF(glAttachShader)(e->sprog, fs);
    GLF(glLinkProgram)(e->sprog);
    GLF(glUseProgram)(e->sprog);
    e->s_color = GLF(glGetUniformLocation)(e->sprog, "spriteColor");
    GLF(glUniformMatrix4fv)(GLF(glGetUniformLocation)(e->sprog, "projection"), 1, 0, proj);
    GLF(glUniform1i)(GLF(glGetUniformLocation)(e->sprog, "image"), 0);
    GLF(glGenVertexArrays)(1, &e->svao);
    GLF(glBindVertexArray)(e->svao);
    GLF(glGenBuffers)(1, &e->svbo);
    GLF(glBindBuffer)(GL_ARRAY_BUFFER, e->svbo);
    GLF(glVertexAttribPointer)(0, 4, GL_FLOAT, 0, 4 * (int)sizeof(float), (const void *)0);
    GLF(glEnableVertexAttribArray)(0);
    GLF(glBindVertexArray)(e->vao);
    GLF(glBindBuffer)(GL_ARRAY_BUFFER, e->vbo);
    GLF(glUseProgram)(e->prog);
    e->s_ok = e->s_color >= 0 ? 1 : -1;
    sel_log("motion: %s (glGetError=0x%x)", e->s_ok > 0 ? "the graphics chip moves the cards"
            : "no sprite shader here, the processor moves the cards", GLF(glGetError)());
    return e->s_ok;
}

/* send what the chip has not got of this picture; leaves it bound */
static void sprites_send(struct egl_stern *e, struct pic *p)
{
    int x, y, w, h;
    const unsigned char *px;
    GLF(glActiveTexture)(GL_TEXTURE0);
    if (!p->tex) {
        GLF(glGenTextures)(1, &p->tex);
        GLF(glBindTexture)(GL_TEXTURE_2D, p->tex);
        GLF(glTexParameteri)(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
        GLF(glTexParameteri)(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
        GLF(glTexParameteri)(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
        GLF(glTexParameteri)(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    } else {
        GLF(glBindTexture)(GL_TEXTURE_2D, p->tex);
    }
    if (p->tw != p->g.w || p->th != p->g.h) {
        GLF(glTexImage2D)(GL_TEXTURE_2D, 0, GL_RGBA, p->g.w, p->g.h, 0, GL_RGBA, GL_UNSIGNED_BYTE, p->g.px);
        p->tw = p->g.w;
        p->th = p->g.h;
        e->uploaded += (long long)p->tw * p->th * 4;
    } else if ((px = gfx_pack(&p->g, 0, &x, &y, &w, &h)) != 0) {
        GLF(glTexSubImage2D)(GL_TEXTURE_2D, 0, x, y, w, h, GL_RGBA, GL_UNSIGNED_BYTE, px);
        e->uploaded += (long long)w * h * 4;
    }
    gfx_clean(&p->g);
}


static void sprites_draw(struct egl_stern *e, const struct sprite *s, int n, int invert)
{
    static float q[SPRITES_MAX * 24];
    int i, k;
    if (n > SPRITES_MAX) n = SPRITES_MAX;
    for (i = 0; i < n; i++) {
        float x0 = (float)s[i].x, y0 = (float)s[i].y, x1 = x0 + (float)s[i].w, y1 = y0 + (float)s[i].h;
        float W = (float)s[i].p->g.w, H = (float)s[i].p->g.h;
        float u0 = s[i].sx / W, v0 = s[i].sy / H, u1 = (s[i].sx + s[i].sw) / W, v1 = (s[i].sy + s[i].sh) / H;
        float t[24] = { x0, y0, u0, v0,   x1, y0, u1, v0,   x1, y1, u1, v1,
                        x0, y0, u0, v0,   x1, y1, u1, v1,   x0, y1, u0, v1 };
        if (invert)                     /* the canvas's own half turn (gfx_pack) */
            for (k = 0; k < 24; k += 4) { t[k] = (float)e->tex_w - t[k]; t[k + 1] = (float)e->tex_h - t[k + 1]; }
        for (k = 0; k < 24; k++) q[i * 24 + k] = t[k];
        sprites_send(e, s[i].p);
    }
    GLF(glUseProgram)(e->sprog);
    GLF(glBindVertexArray)(e->svao);
    GLF(glBindBuffer)(GL_ARRAY_BUFFER, e->svbo);
    GLF(glBufferData)(GL_ARRAY_BUFFER, (long)n * 24 * (long)sizeof(float), q, GL_DYNAMIC_DRAW);
    for (i = 0; i < n; i++) {
        GLF(glBindTexture)(GL_TEXTURE_2D, s[i].p->tex);
        GLF(glUniform4f)(e->s_color, 1.f, 1.f, 1.f, s[i].alpha);
        GLF(glDrawArrays)(GL_TRIANGLES, i * 6, 6);
    }
    /* back to the canvas's own state: egl_stern_frame sets only what it changes */
    GLF(glUseProgram)(e->prog);
    GLF(glBindVertexArray)(e->vao);
    GLF(glBindBuffer)(GL_ARRAY_BUFFER, e->vbo);
    GLF(glBindTexture)(GL_TEXTURE_2D, e->tex);
}
