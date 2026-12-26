// Keep the public and signed-in wordmarks on the same visual lockup.
// The landing page is intentionally light; the workspace follows its own theme.
export function SellerBrand({publicView=false}:{publicView?:boolean}){
 if(publicView)return <a href="#home" className="landing-brand" aria-label="Seller Ampel Kuning"><img src="/wordmark-abu-240.png" alt="Ampel Kuning"/><span>SELLER</span></a>
 return <div className="dashboard-brand" role="img" aria-label="Seller Ampel Kuning"><img className="light-logo" src="/wordmark-abu-240.png" alt=""/><img className="dark-logo" src="/wordmark-putih-240.png" alt=""/><span aria-hidden="true">SELLER</span></div>
}
