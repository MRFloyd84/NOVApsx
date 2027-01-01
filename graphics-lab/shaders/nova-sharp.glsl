// NOVA Graphics Lab. Optional bounded five-tap detail filter.
#ifdef GL_ES
precision mediump float;
#endif
varying vec2 uv;
#if defined(VERTEX)
attribute vec4 VertexCoord;
attribute vec2 TexCoord;
uniform mat4 MVPMatrix;
void main() {
    gl_Position = MVPMatrix * VertexCoord;
    uv = TexCoord;
}
#elif defined(FRAGMENT)
uniform sampler2D Texture;
uniform vec2 TextureSize;
void main() {
    vec2 d = 1.0 / TextureSize;
    vec4 center = texture2D(Texture, uv);
    vec3 n = texture2D(Texture, uv + vec2(0.0, d.y)).rgb;
    vec3 s = texture2D(Texture, uv - vec2(0.0, d.y)).rgb;
    vec3 e = texture2D(Texture, uv + vec2(d.x, 0.0)).rgb;
    vec3 w = texture2D(Texture, uv - vec2(d.x, 0.0)).rgb;
    vec3 lo = min(center.rgb, min(min(n, s), min(e, w)));
    vec3 hi = max(center.rgb, max(max(n, s), max(e, w)));
    vec3 detail = center.rgb - (n+s+e+w)*0.25;
    float r = max(max(hi.r-lo.r, hi.g-lo.g), hi.b-lo.b);
    float gain = 0.32 * (1.0 - smoothstep(0.18, 0.65, r));
    gl_FragColor = vec4(clamp(center.rgb + gain * detail, lo, hi), center.a);
}
#endif
