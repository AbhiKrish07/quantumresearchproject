// Attach a non-simple header to same-origin mutations. The server also checks Origin.
{
  const originalFetch=window.fetch.bind(window);
  window.fetch=(input,init={})=>{
    const url=new URL(typeof input==='string'||input instanceof URL?input:input.url,location.href);
    const method=(init.method||(input instanceof Request?input.method:'GET')).toUpperCase();
    if(url.origin===location.origin&&!['GET','HEAD','OPTIONS'].includes(method)){
      const headers=new Headers(init.headers||(input instanceof Request?input.headers:undefined));
      headers.set('X-QRA-CSRF','1');init={...init,headers};
    }
    return originalFetch(input,init);
  };
}
