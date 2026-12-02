let projectId=new URLSearchParams(window.location.search).get('project')||sessionStorage.getItem('rw-project')||'';
if(projectId)sessionStorage.setItem('rw-project',projectId);
export function selectProject(id:string){projectId=id;sessionStorage.setItem('rw-project',id);}
export function currentProject(){return projectId;}
export function apiUrl(path:string){const url=new URL(path,window.location.origin);if(projectId)url.searchParams.set('project',projectId);return url.pathname+url.search;}
export function apiFetch(input:RequestInfo|URL,init?:RequestInit){
  const headers=new Headers(init?.headers||(input instanceof Request?input.headers:undefined));
  if(projectId&&!headers.has('X-Workstation-Project'))headers.set('X-Workstation-Project',projectId);
  return window.fetch(input,{...init,headers}).then(response=>{
    // On a team server, the sign-in proxy answers 401 once a session ends.
    if(response.status===401)window.dispatchEvent(new Event(SIGNED_OUT));
    return response;
  });
}
export const SIGNED_OUT='workstation:signed-out';
export type Me={mode:'local'|'server';user:{id:string;name:string;email?:string}};
