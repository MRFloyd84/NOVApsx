#version 450
// NOVA Graphics Lab. Bounded five-tap detail filter; optional post-process.
#pragma name NovaSharp
#pragma format R8G8B8A8_UNORM
layout(set = 0, binding = 0, std140) uniform UBO {
    mat4 MVP;
    vec4 SourceSize;
};
#pragma stage vertex
layout(location = 0) in vec4 Position;
layout(location = 1) in vec2 TexCoord;
layout(location = 0) out vec2 uv;
void main() {
    gl_Position = MVP * Position;
    uv = TexCoord;
}
#pragma stage fragment
layout(location = 0) in vec2 uv;
layout(location = 0) out vec4 FragColor;
layout(set = 0, binding = 1) uniform sampler2D Source;
void main() {
    vec2 d = SourceSize.zw;
    vec4 center = texture(Source, uv);
    vec3 n = texture(Source, uv + vec2(0.0, d.y)).rgb;
    vec3 s = texture(Source, uv - vec2(0.0, d.y)).rgb;
    vec3 e = texture(Source, uv + vec2(d.x, 0.0)).rgb;
    vec3 w = texture(Source, uv - vec2(d.x, 0.0)).rgb;
    vec3 lo = min(center.rgb, min(min(n, s), min(e, w)));
    vec3 hi = max(center.rgb, max(max(n, s), max(e, w)));
    vec3 detail = center.rgb - (n+s+e+w)*0.25;
    // Avoid overshooting the local sample range and attenuate hard edges.
    float range = max(max(hi.r-lo.r, hi.g-lo.g), hi.b-lo.b);
    float gain = 0.32 * (1.0 - smoothstep(0.18, 0.65, range));
    vec3 sharpened = clamp(center.rgb + gain * detail, lo, hi);
    FragColor = vec4(sharpened, center.a);
}
