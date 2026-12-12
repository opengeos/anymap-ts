import{n as e,s as t}from"./buffer-transform-BjWDewa0.js";import{_ as n}from"./expression-BBhQuFUM.js";import{c as r,n as i,r as a,s as o,t as s}from"./layer-Bu3KhJh9.js";import{Ot as c}from"./globe-viewport-DEP-DYge.js";import{t as l}from"./composite-layer-DkIiIA-O.js";import{r as u,t as d}from"./color-utils-CyIHsvrK.js";var f=`transform_output`,p=class{device;model;sampler;currentIndex=0;samplerTextureMap=null;bindings=[];resources={};constructor(r,i){this.device=r,this.sampler=r.createSampler({addressModeU:`clamp-to-edge`,addressModeV:`clamp-to-edge`,minFilter:`nearest`,magFilter:`nearest`,mipmapFilter:`nearest`}),this.model=new e(this.device,{id:i.id||n(`texture-transform-model`),fs:i.fs||t({input:i.targetTextureVarying,inputChannels:i.targetTextureChannels,output:f}),vertexCount:i.vertexCount,...i}),this._initialize(i),Object.seal(this)}destroy(){this.model.destroy();for(let e of this.bindings)e.framebuffer?.destroy()}delete(){this.destroy()}run(e){let{framebuffer:t}=this.bindings[this.currentIndex],n=this.device.beginRenderPass({framebuffer:t,...e});this.model.draw(n),n.end(),this.device.submit()}getTargetTexture(){let{targetTexture:e}=this.bindings[this.currentIndex];return e}getFramebuffer(){return this.bindings[this.currentIndex].framebuffer}_initialize(e){this._updateBindings(e)}_updateBindings(e){this.bindings[this.currentIndex]=this._updateBinding(this.bindings[this.currentIndex],e)}_updateBinding(e,{sourceBuffers:t,sourceTextures:n,targetTexture:r}){if(e||={sourceBuffers:{},sourceTextures:{},targetTexture:null},Object.assign(e.sourceTextures,n),Object.assign(e.sourceBuffers,t),r){e.targetTexture=r;let{width:t,height:n}=r;e.framebuffer&&e.framebuffer.destroy(),e.framebuffer=this.device.createFramebuffer({id:`transform-framebuffer`,width:t,height:n,colorAttachments:[r]}),e.framebuffer.resize({width:t,height:n})}return e}_setSourceTextureParameters(){let e=this.currentIndex,{sourceTextures:t}=this.bindings[e];for(let e in t)t[e].sampler=this.sampler}};function m(e){let t=e.map(e=>e[0]),n=e.map(e=>e[1]),r=Math.min.apply(null,t),i=Math.max.apply(null,t);return[r,Math.min.apply(null,n),i,Math.max.apply(null,n)]}function h(e,t){return t[0]>=e[0]&&t[2]<=e[2]&&t[1]>=e[1]&&t[3]<=e[3]}var g=new Float32Array(12);function _(e,t=2){let n=0;for(let r of e)for(let e=0;e<t;e++)g[n++]=r[e]||0;return g}function v(e,t,n){let[r,i,a,o]=e,s=a-r,c=o-i,l=s,u=c;s/c<t/n?l=t/n*c:u=n/t*s,l<t&&(l=t,u=n);let d=(a+r)/2,f=(o+i)/2;return[d-l/2,f-u/2,d+l/2,f+u/2]}function y(e,t){let[n,r,i,a]=t;return[(e[0]-n)/(i-n),(e[1]-r)/(a-r)]}var b=`struct TriangleAttributes {
  @location(0) positions: vec3<f32>,
  @location(1) texCoords: vec2<f32>,
};

struct TriangleVaryings {
  @builtin(position) position: vec4<f32>,
  @location(0) textureCoordinates: vec2<f32>,
  @location(1) intensityMinimum: f32,
  @location(2) intensityMaximum: f32,
};

@vertex
fn vertexMain(attributes: TriangleAttributes) -> TriangleVaryings {
  var output: TriangleVaryings;
  output.position = project_position_to_clipspace(
    attributes.positions,
    vec3<f32>(0.0),
    vec3<f32>(0.0)
  );
  // WebGPU render-target textures use a top-left origin.
  output.textureCoordinates = vec2<f32>(attributes.texCoords.x, 1.0 - attributes.texCoords.y);

  let maxWeights = textureLoad(maxTexture, vec2<i32>(0), 0);
  var maximumValue = select(maxWeights.r, maxWeights.g, triangle.aggregationMode > 0.5);
  var minimumValue = maximumValue * triangle.threshold;

  if (triangle.colorDomain.y > 0.0) {
    maximumValue = triangle.colorDomain.y;
    minimumValue = triangle.colorDomain.x;
  }

  output.intensityMaximum = triangle.intensity / maximumValue;
  output.intensityMinimum = triangle.intensity / minimumValue;
  return output;
}

@fragment
fn fragmentMain(varyings: TriangleVaryings) -> @location(0) vec4<f32> {
  let weights = textureSample(weightsTexture, weightsTextureSampler, varyings.textureCoordinates);
  var weight = weights.r;

  if (triangle.aggregationMode > 0.5) {
    weight /= max(1.0, weights.a);
  }

  let colorCoordinates = vec2<f32>(
    clamp(weight * varyings.intensityMaximum, 0.0, 1.0),
    0.5
  );
  var color = textureSample(colorTexture, colorTextureSampler, colorCoordinates);

  if (weight <= 0.0) {
    discard;
  }

  color.a *= min(weight * varyings.intensityMinimum, 1.0) * layer.opacity;
  return deckgl_premultiplied_alpha(color);
}
`,x=`#version 300 es
#define SHADER_NAME heatp-map-layer-vertex-shader
uniform sampler2D maxTexture;
in vec3 positions;
in vec2 texCoords;
out vec2 vTexCoords;
out float vIntensityMin;
out float vIntensityMax;
void main(void) {
gl_Position = project_position_to_clipspace(positions, vec3(0.0), vec3(0.0));
vTexCoords = texCoords;
vec4 maxTexture = texture(maxTexture, vec2(0.5));
float maxValue = triangle.aggregationMode < 0.5 ? maxTexture.r : maxTexture.g;
float minValue = maxValue * triangle.threshold;
if (triangle.colorDomain[1] > 0.) {
maxValue = triangle.colorDomain[1];
minValue = triangle.colorDomain[0];
}
vIntensityMax = triangle.intensity / maxValue;
vIntensityMin = triangle.intensity / minValue;
}
`,S=`#version 300 es
#define SHADER_NAME triangle-layer-fragment-shader
precision highp float;
uniform sampler2D weightsTexture;
uniform sampler2D colorTexture;
in vec2 vTexCoords;
in float vIntensityMin;
in float vIntensityMax;
out vec4 fragColor;
vec4 getLinearColor(float value) {
float factor = clamp(value * vIntensityMax, 0., 1.);
vec4 color = texture(colorTexture, vec2(factor, 0.5));
color.a *= min(value * vIntensityMin, 1.0);
return color;
}
void main(void) {
vec4 weights = texture(weightsTexture, vTexCoords);
float weight = weights.r;
if (triangle.aggregationMode > 0.5) {
weight /= max(1.0, weights.a);
}
if (weight <= 0.) {
discard;
}
vec4 linearColor = getLinearColor(weight);
linearColor.a *= layer.opacity;
fragColor = linearColor;
}
`,C=`struct triangleUniforms {
  aggregationMode: f32,
  colorDomain: vec2<f32>,
  intensity: f32,
  threshold: f32,
};

@group(0) @binding(auto) var<uniform> triangle: triangleUniforms;
@group(0) @binding(auto) var colorTexture: texture_2d<f32>;
@group(0) @binding(auto) var colorTextureSampler: sampler;
@group(0) @binding(auto) var maxTexture: texture_2d<f32>;
@group(0) @binding(auto) var weightsTexture: texture_2d<f32>;
@group(0) @binding(auto) var weightsTextureSampler: sampler;
`,w=`layout(std140) uniform triangleUniforms {
  float aggregationMode;
  vec2 colorDomain;
  float intensity;
  float threshold;
} triangle;
`,T={name:`triangle`,source:C,vs:w,fs:w,uniformTypes:{aggregationMode:`f32`,colorDomain:`vec2<f32>`,intensity:`f32`,threshold:`f32`}},E=class extends s{getShaders(){return super.getShaders({source:b,vs:x,fs:S,modules:[o,r,T]})}initializeState({device:e}){this.setState({model:this._getModel(e)})}_getModel(t){let{vertexCount:n,data:r}=this.props;return new e(t,{...this.getShaders(),id:this.props.id,attributes:r.attributes,bufferLayout:[{name:`positions`,format:`float32x3`},{name:`texCoords`,format:`float32x2`}],topology:`triangle-strip`,vertexCount:n})}draw(){let{model:e}=this.state,{aggregationMode:t,colorDomain:n,intensity:r,threshold:i,colorTexture:a,maxTexture:o,weightsTexture:s}=this.props,c={aggregationMode:t,colorDomain:n,intensity:r,threshold:i,colorTexture:a,maxTexture:o,weightsTexture:s};e.shaderInputs.setProps({triangle:c}),e.draw(this.context.renderPass)}};E.layerName=`TriangleLayer`;function D(e,t){let n={};for(let r in e)t.includes(r)||(n[r]=e[r]);return n}var O=class extends l{initializeAggregationLayer(e){super.initializeState(this.context),this.setState({ignoreProps:D(this.constructor._propTypes,e.data.props),dimensions:e})}updateState(e){super.updateState(e);let{changeFlags:t}=e;if(t.extensionsChanged){let e=this.getShaders({});e&&e.defines&&(e.defines.NON_INSTANCED_MODEL=1),this.updateShaders(e)}this._updateAttributes()}updateAttributes(e){this.setState({changedAttributes:e})}getAttributes(){return this.getAttributeManager().getAttributes()}getModuleSettings(){let{viewport:e,mousePosition:t,device:n}=this.context;return Object.assign(Object.create(this.props),{viewport:e,mousePosition:t,picking:{isActive:0},devicePixelRatio:n.canvasContext.cssToDeviceRatio()})}updateShaders(e){}isAggregationDirty(e,t={}){let{props:n,oldProps:r,changeFlags:a}=e,{compareAll:o=!1,dimension:s}=t,{ignoreProps:c}=this.state,{props:l,accessors:u=[]}=s,{updateTriggersChanged:d}=a;if(a.dataChanged)return!0;if(d){if(d.all)return!0;for(let e of u)if(d[e])return!0}if(o)return a.extensionsChanged?!0:i({oldProps:r,newProps:n,ignoreProps:c,propTypes:this.constructor._propTypes});for(let e of l)if(n[e]!==r[e])return!0;return!1}isAttributeChanged(e){let{changedAttributes:t}=this.state;return e?t&&t[e]!==void 0:!k(t)}_getAttributeManager(){return new a(this.context.device,{id:this.props.id,stats:this.context.stats})}};O.layerName=`AggregationLayer`;function k(e){let t=!0;for(let n in e){t=!1;break}return t}var A=`#version 300 es
in vec3 positions;
in vec3 positions64Low;
in float weights;
out vec4 weightsTexture;
void main()
{
weightsTexture = vec4(weights * weight.weightsScale, 0., 0., 1.);
float radiusTexels = project_pixel_size(weight.radiusPixels) * weight.textureWidth / (weight.commonBounds.z - weight.commonBounds.x);
gl_PointSize = radiusTexels * 2.;
vec3 commonPosition = project_position(positions, positions64Low);
gl_Position.xy = (commonPosition.xy - weight.commonBounds.xy) / (weight.commonBounds.zw - weight.commonBounds.xy) ;
gl_Position.xy = (gl_Position.xy * 2.) - (1.);
gl_Position.w = 1.0;
}
`,j=`#version 300 es
in vec4 weightsTexture;
out vec4 fragColor;
float gaussianKDE(float u){
return pow(2.71828, -u*u/0.05555)/(1.77245385*0.166666);
}
void main()
{
float dist = length(gl_PointCoord - vec2(0.5, 0.5));
if (dist > 0.5) {
discard;
}
fragColor = weightsTexture * gaussianKDE(2. * dist);
DECKGL_FILTER_COLOR(fragColor, geometry);
}
`,M=`#version 300 es
uniform sampler2D inTexture;
out vec4 outTexture;
void main()
{
int yIndex = gl_VertexID / int(maxWeight.textureSize);
int xIndex = gl_VertexID - (yIndex * int(maxWeight.textureSize));
vec2 uv = (0.5 + vec2(float(xIndex), float(yIndex))) / maxWeight.textureSize;
outTexture = texture(inTexture, uv);
gl_Position = vec4(0.0, 0.0, 0.0, 1.0);
gl_PointSize = 1.0;
}
`,N=`#version 300 es
in vec4 outTexture;
out vec4 fragColor;
void main() {
fragColor = outTexture;
fragColor.g = outTexture.r / max(1.0, outTexture.a);
}
`,P=`struct MaxWeightVaryings {
  @builtin(position) position: vec4<f32>,
  @location(0) weights: vec4<f32>,
};

const MAX_WEIGHT_REDUCTION_SIZE: u32 = 16u;

@vertex
fn vertexMain(@builtin(vertex_index) vertexIndex: u32) -> MaxWeightVaryings {
  var output: MaxWeightVaryings;
  let textureSize = u32(maxWeight.textureSize);
  let reducedTextureSize =
    (textureSize + MAX_WEIGHT_REDUCTION_SIZE - 1u) / MAX_WEIGHT_REDUCTION_SIZE;
  let blockCoordinates = vec2<u32>(
    vertexIndex % reducedTextureSize,
    vertexIndex / reducedTextureSize
  );
  var maximumWeights = vec4<f32>(0.0);

  for (var y = 0u; y < MAX_WEIGHT_REDUCTION_SIZE; y++) {
    for (var x = 0u; x < MAX_WEIGHT_REDUCTION_SIZE; x++) {
      let textureCoordinates = blockCoordinates * MAX_WEIGHT_REDUCTION_SIZE + vec2<u32>(x, y);

      if (textureCoordinates.x < textureSize && textureCoordinates.y < textureSize) {
        let weights = textureLoad(inTexture, vec2<i32>(textureCoordinates), 0);
        maximumWeights.r = max(maximumWeights.r, weights.r);
        maximumWeights.g = max(maximumWeights.g, weights.r / max(1.0, weights.a));
        maximumWeights.b = max(maximumWeights.b, weights.b);
        maximumWeights.a = max(maximumWeights.a, weights.a);
      }
    }
  }

  output.position = vec4<f32>(0.0, 0.0, 0.0, 1.0);
  output.weights = maximumWeights;
  return output;
}

@fragment
fn fragmentMain(varyings: MaxWeightVaryings) -> @location(0) vec4<f32> {
  return varyings.weights;
}
`,F=`struct WeightAttributes {
  @builtin(vertex_index) vertexIndex: u32,
  @location(0) instancePositions: vec3<f32>,
  @location(1) instancePositions64Low: vec3<f32>,
  @location(2) instanceWeights: f32,
};

struct WeightVaryings {
  @builtin(position) position: vec4<f32>,
  @location(0) pointCoordinates: vec2<f32>,
  @location(1) weights: vec4<f32>,
};

const WEIGHT_QUAD_POSITIONS = array<vec2<f32>, 6>(
  vec2<f32>(-1.0, -1.0),
  vec2<f32>(1.0, -1.0),
  vec2<f32>(-1.0, 1.0),
  vec2<f32>(-1.0, 1.0),
  vec2<f32>(1.0, -1.0),
  vec2<f32>(1.0, 1.0)
);

@vertex
fn vertexMain(attributes: WeightAttributes) -> WeightVaryings {
  var output: WeightVaryings;
  let commonPosition = project_position_vec3_f64(
    attributes.instancePositions,
    attributes.instancePositions64Low
  );
  let clipPosition =
    (commonPosition.xy - weight.commonBounds.xy) /
    (weight.commonBounds.zw - weight.commonBounds.xy) * 2.0 - vec2<f32>(1.0);
  let radiusTexels =
    project_pixel_size_float(weight.radiusPixels) * weight.textureWidth /
    (weight.commonBounds.z - weight.commonBounds.x);
  let offset = WEIGHT_QUAD_POSITIONS[attributes.vertexIndex];

  output.position = vec4<f32>(
    clipPosition + offset * radiusTexels * 2.0 / weight.textureWidth,
    0.0,
    1.0
  );
  output.pointCoordinates = (offset + vec2<f32>(1.0)) * 0.5;
  output.weights = vec4<f32>(attributes.instanceWeights * weight.weightsScale, 0.0, 0.0, 1.0);
  return output;
}

@fragment
fn fragmentMain(varyings: WeightVaryings) -> @location(0) vec4<f32> {
  let distanceFromCenter = length(varyings.pointCoordinates - vec2<f32>(0.5));
  if (distanceFromCenter > 0.5) {
    discard;
  }

  let gaussian = exp(-pow(2.0 * distanceFromCenter, 2.0) / 0.05555) /
    (1.77245385 * 0.166666);
  return varyings.weights * gaussian;
}
`,I={name:`weight`,source:`struct weightUniforms {
  commonBounds: vec4<f32>,
  radiusPixels: f32,
  textureWidth: f32,
  weightsScale: f32,
};

@group(0) @binding(auto) var<uniform> weight: weightUniforms;
`,vs:`layout(std140) uniform weightUniforms {
  vec4 commonBounds;
  float radiusPixels;
  float textureWidth;
  float weightsScale;
} weight;
`,uniformTypes:{commonBounds:`vec4<f32>`,radiusPixels:`f32`,textureWidth:`f32`,weightsScale:`f32`}},L={name:`maxWeight`,source:`struct maxWeightUniforms {
  textureSize: f32,
};

@group(0) @binding(auto) var<uniform> maxWeight: maxWeightUniforms;
@group(0) @binding(auto) var inTexture: texture_2d<f32>;
`,vs:`layout(std140) uniform maxWeightUniforms {
  float textureSize;
} maxWeight;
`,uniformTypes:{textureSize:`f32`}},R=2,z=16,B={format:`rgba8unorm`,dimension:`2d`,width:1,height:1,sampler:{minFilter:`linear`,magFilter:`linear`,addressModeU:`clamp-to-edge`,addressModeV:`clamp-to-edge`}},V=[0,0],H={SUM:0,MEAN:1},U={getPosition:{type:`accessor`,value:e=>e.position},getWeight:{type:`accessor`,value:1},intensity:{type:`number`,min:0,value:1},radiusPixels:{type:`number`,min:1,max:100,value:50},colorRange:u,threshold:{type:`number`,min:0,max:1,value:.05},colorDomain:{type:`array`,value:null,optional:!0},aggregation:`SUM`,weightsTextureSize:{type:`number`,min:128,max:2048,value:2048},debounceTimeout:{type:`number`,min:0,max:1e3,value:500}},W=[`float32-renderable-webgl`,`texture-blend-float-webgl`],G={data:{props:[`radiusPixels`]}},K=class extends O{getShaders(e){let t=[o];return e.modules&&(t=[...t,...e.modules]),super.getShaders({...e,modules:t})}initializeState(){super.initializeAggregationLayer(G),this.setState({colorDomain:V}),this._setupTextureParams(),this._setupAttributes(),this._setupResources()}shouldUpdateState({changeFlags:e}){return e.somethingChanged}updateState(e){super.updateState(e),this._updateHeatmapState(e)}_updateHeatmapState(e){let{props:t,oldProps:n}=e,r=this._getChangeFlags(e);if((r.dataChanged||r.viewportChanged)&&(r.boundsChanged=this._updateBounds(r.dataChanged),this._updateTextureRenderingBounds()),r.dataChanged||r.boundsChanged){if(clearTimeout(this.state.updateTimer),this.setState({isWeightMapDirty:!0}),r.dataChanged){let e=this.getShaders({vs:A,fs:j});this._createWeightsTransform(e)}}else r.viewportZoomChanged&&this._debouncedUpdateWeightmap();t.colorRange!==n.colorRange&&this._updateColorTexture(e),this.state.isWeightMapDirty&&this._updateWeightmap(),this.setState({zoom:e.context.viewport.zoom})}renderLayers(){let{weightsTexture:e,triPositionBuffer:t,triTexCoordBuffer:n,maxWeightsTexture:r,colorTexture:i,colorDomain:a}=this.state,{updateTriggers:o,intensity:s,threshold:c,aggregation:l}=this.props;return new(this.getSubLayerClass(`triangle`,E))(this.getSubLayerProps({id:`triangle-layer`,updateTriggers:o}),{coordinateSystem:`default`,data:{attributes:{positions:t,texCoords:n}},vertexCount:4,maxTexture:r,colorTexture:i,aggregationMode:H[l]||0,weightsTexture:e,intensity:s,threshold:c,colorDomain:a})}finalizeState(e){super.finalizeState(e);let{weightsTransform:t,weightsTexture:n,maxWeightTransform:r,maxWeightsTexture:i,triPositionBuffer:a,triTexCoordBuffer:o,colorTexture:s,updateTimer:c}=this.state;t?.destroy(),n?.destroy(),r?.destroy(),i?.destroy(),a?.destroy(),o?.destroy(),s?.destroy(),c&&clearTimeout(c)}_getAttributeManager(){return new a(this.context.device,{id:this.props.id,stats:this.context.stats})}_getChangeFlags(e){let t={},{dimensions:n}=this.state;t.dataChanged=this.isAttributeChanged()&&`attribute changed`||this.isAggregationDirty(e,{compareAll:!0,dimension:n.data})&&`aggregation is dirty`,t.viewportChanged=e.changeFlags.viewportChanged;let{zoom:r}=this.state;return e.context.viewport&&e.context.viewport.zoom===r||(t.viewportZoomChanged=!0),t}_createTextures(){let{textureSize:e,format:t}=this.state;this.setState({weightsTexture:this.context.device.createTexture({...B,width:e,height:e,format:t}),maxWeightsTexture:this.context.device.createTexture({...B,width:1,height:1,format:t})})}_setupAttributes(){let e=this.getAttributeManager();this.context.device.type===`webgpu`?(e.addInstanced({instancePositions:{size:3,type:`float64`,accessor:`getPosition`,transform:e=>[e[0],e[1],e[2]??0]},instanceWeights:{size:1,accessor:`getWeight`}}),this.setState({positionAttributeName:`instancePositions`})):(e.add({positions:{size:3,type:`float64`,accessor:`getPosition`},weights:{size:1,accessor:`getWeight`}}),this.setState({positionAttributeName:`positions`}))}_setupTextureParams(){let{device:e}=this.context,{weightsTextureSize:t}=this.props,n=Math.min(t,e.limits.maxTextureDimension2D),r=e.type===`webgpu`,i=r?e.getTextureFormatCapabilities(`rgba16float`).blend:W.every(t=>e.features.has(t)),a=i?r?`rgba16float`:`rgba32float`:`rgba8unorm`,o=i?1:1/255;this.setState({textureSize:n,format:a,weightsScale:o}),i||c.warn(`HeatmapLayer: ${this.id} rendering to float texture not supported, falling back to low precision format`)()}_createWeightsTransform(e){let{weightsTransform:t}=this.state,{weightsTexture:n}=this.state,r=this.context.device.type===`webgpu`,i=this.getAttributeManager();t?.destroy(),t=new p(this.context.device,{id:`${this.id}-weights-transform`,...e,source:F,bufferLayout:i.getBufferLayouts({isInstanced:r}),vertexCount:r?6:1,...r?{colorAttachmentFormats:[n.format],isInstanced:!0,instanceCount:this.getNumInstances()}:{},targetTexture:n,parameters:{depthWriteEnabled:!1,blend:!0,blendColorOperation:`add`,blendColorSrcFactor:`one`,blendColorDstFactor:`one`,blendAlphaSrcFactor:`one`,blendAlphaDstFactor:`one`},topology:r?`triangle-list`:`point-list`,modules:[...e.modules,I]}),this.setState({weightsTransform:t})}_setupResources(){this._createTextures();let{device:e}=this.context,{textureSize:t,weightsTexture:n,maxWeightsTexture:r}=this.state,i=this.getShaders({vs:A,fs:j});this._createWeightsTransform(i);let a=this.getShaders({source:P,vs:M,fs:N,modules:[L]}),o=new p(e,{id:`${this.id}-max-weights-transform`,targetTexture:r,...a,...e.type===`webgpu`?{colorAttachmentFormats:[r.format]}:{},vertexCount:e.type===`webgpu`?Math.ceil(t/z)**2:t*t,topology:`point-list`,parameters:{depthWriteEnabled:!1,blend:!0,blendColorOperation:`max`,blendAlphaOperation:`max`,blendColorSrcFactor:`one`,blendColorDstFactor:`one`,blendAlphaSrcFactor:`one`,blendAlphaDstFactor:`one`}}),s={inTexture:n,textureSize:t};o.model.shaderInputs.setProps({maxWeight:s}),this.setState({weightsTexture:n,maxWeightsTexture:r,maxWeightTransform:o,zoom:null,triPositionBuffer:e.createBuffer({byteLength:48}),triTexCoordBuffer:e.createBuffer({byteLength:48})})}updateShaders(e){this._createWeightsTransform({vs:A,fs:j,...e})}_updateMaxWeightValue(){let{maxWeightTransform:e}=this.state;e.run({parameters:{viewport:[0,0,1,1]},clearColor:[0,0,0,0]})}_updateBounds(e=!1){let{viewport:t}=this.context,n=[t.unproject([0,0]),t.unproject([t.width,0]),t.unproject([0,t.height]),t.unproject([t.width,t.height])].map(e=>e.map(Math.fround)),r=m(n),i={visibleWorldBounds:r,viewportCorners:n},a=!1;if(e||!this.state.worldBounds||!h(this.state.worldBounds,r)){let e=this._worldToCommonBounds(r),t=this._commonToWorldBounds(e);this.props.coordinateSystem===`lnglat`&&(t[1]=Math.max(t[1],-85.051129),t[3]=Math.min(t[3],85.051129),t[0]=Math.max(t[0],-360),t[2]=Math.min(t[2],360));let n=this._worldToCommonBounds(t);i.worldBounds=t,i.normalizedCommonBounds=n,a=!0}return this.setState(i),a}_updateTextureRenderingBounds(){let{triPositionBuffer:e,triTexCoordBuffer:t,normalizedCommonBounds:n,viewportCorners:r}=this.state,{viewport:i}=this.context;e.write(_(r,3));let a=r.map(e=>y(i.projectPosition(e),n));t.write(_(a,2))}_updateColorTexture(e){let{colorRange:t}=e.props,{colorTexture:n}=this.state,r=d(t,!1,Uint8Array);n?.destroy(),n=this.context.device.createTexture({...B,data:r,width:t.length,height:1}),this.setState({colorTexture:n})}_updateWeightmap(){let{radiusPixels:e,colorDomain:t,aggregation:n}=this.props,{worldBounds:r,textureSize:i,weightsScale:a,weightsTexture:o}=this.state,s=this.state.weightsTransform;this.state.isWeightMapDirty=!1;let c=this._worldToCommonBounds(r,{useLayerCoordinateSystem:!0});if(t&&n===`SUM`){let{viewport:e}=this.context,n=e.distanceScales.metersPerUnit[2]*(c[2]-c[0])/i;this.state.colorDomain=[t[0]*n*a,t[1]*n*a]}else this.state.colorDomain=t||V;let l=this.getAttributeManager().getAttributes(),u=this.getModuleSettings();if(this._setModelAttributes(s.model,l),this.context.device.type===`webgpu`){let e=this.getNumInstances();s.model.setVertexCount(e>0?6:0),s.model.setInstanceCount(e)}else s.model.setVertexCount(this.getNumInstances());let d={radiusPixels:e,commonBounds:c,textureWidth:i,weightsScale:a,weightsTexture:o},{viewport:f,devicePixelRatio:p,coordinateSystem:m,coordinateOrigin:h}=u,{modelMatrix:g}=this.props;s.model.shaderInputs.setProps({project:{viewport:f,devicePixelRatio:p,modelMatrix:g,coordinateSystem:m,coordinateOrigin:h},weight:d}),s.run({parameters:{viewport:[0,0,i,i]},clearColor:[0,0,0,0]}),this._updateMaxWeightValue()}_debouncedUpdateWeightmap(e=!1){let{updateTimer:t}=this.state,{debounceTimeout:n}=this.props;e?(t=null,this._updateBounds(!0),this._updateTextureRenderingBounds(),this.setState({isWeightMapDirty:!0})):(this.setState({isWeightMapDirty:!1}),clearTimeout(t),t=setTimeout(this._debouncedUpdateWeightmap.bind(this,!0),n)),this.setState({updateTimer:t})}_worldToCommonBounds(e,t={}){let{useLayerCoordinateSystem:n=!1}=t,[r,i,a,o]=e,{viewport:s}=this.context,{textureSize:c}=this.state,{coordinateSystem:l}=this.props,u=n&&(l===`lnglat-offsets`||l===`meter-offsets`),d=u?s.projectPosition(this.props.coordinateOrigin):[0,0],f=c*R/s.scale,p,m;return n&&!u?(p=this.projectPosition([r,i,0]),m=this.projectPosition([a,o,0])):(p=s.projectPosition([r,i,0]),m=s.projectPosition([a,o,0])),v([p[0]-d[0],p[1]-d[1],m[0]-d[0],m[1]-d[1]],f,f)}_commonToWorldBounds(e){let[t,n,r,i]=e,{viewport:a}=this.context,o=a.unprojectPosition([t,n]),s=a.unprojectPosition([r,i]);return o.slice(0,2).concat(s.slice(0,2))}};K.layerName=`HeatmapLayer`,K.defaultProps=U;export{K as t};