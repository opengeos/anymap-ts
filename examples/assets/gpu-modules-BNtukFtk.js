var e={name:`create-texture-unorm`,inject:{"fs:#decl":`uniform sampler2D textureName;`,"fs:DECKGL_FILTER_COLOR":`
      color = texture(textureName, geometry.uv);
    `},getUniforms:e=>({textureName:e.textureName})},t=`colormap`,n={name:t,fs:`\
uniform ${t}Uniforms {
  int colormapIndex;
  float reversed;
} ${t};
`,inject:{"fs:#decl":`precision highp sampler2DArray;
uniform sampler2DArray colormapTexture;
`,"fs:DECKGL_FILTER_COLOR":`
      float idx = mix(color.r, 1.0 - color.r, ${t}.reversed);
      color = texture(
        colormapTexture,
        vec3(idx, 0.5, float(${t}.colormapIndex))
      );
    `},uniformTypes:{colormapIndex:`i32`,reversed:`f32`},getUniforms:e=>({colormapTexture:e.colormapTexture,colormapIndex:e.colormapIndex??0,reversed:e.reversed??!1})},r=`nodata`,i={name:r,fs:`\
uniform ${r}Uniforms {
  float value;
} ${r};
`,inject:{"fs:DECKGL_FILTER_COLOR":`
    if (color.r == nodata.value || (isnan(nodata.value) && isnan(color.r))) {
      discard;
    }
    `},uniformTypes:{value:`f32`},getUniforms:e=>({value:e.value})},a={name:`mask-texture`,inject:{"fs:#decl":`uniform sampler2D maskTexture;`,"fs:DECKGL_FILTER_COLOR":`
      float maskValue = texture(maskTexture, geometry.uv).r;
      if (maskValue == 0.0) {
        discard;
      }
    `},getUniforms:e=>({maskTexture:e.maskTexture})};export{e as i,i as n,n as r,a as t};