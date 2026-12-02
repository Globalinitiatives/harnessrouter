// /myaccount is now /myaccount/overview.
//
// WHY A REDIRECT RATHER THAN A DUPLICATE. The self-service area is three pages: who you are (/myaccount/overview), your credentials
// (/myaccount/security) and what your account resolves to (/myaccount/permissions). A landing
// page listing those three would be a page whose only content is three links, and it would
// have to be maintained whenever a page is added. It lands on the overview because "where am
// I" is the question a bare /myaccount URL is asking, and it is the answer that is safe to
// show first.
//
// WHY SERVER-SIDE. `redirect()` in a server component is decided before any markup exists, so there
// is no moment where the old heading flashes and then changes, and no client router to depend on.
// The alternative -- a client component calling `router.replace()` -- needs the page to be
// interactive first, and for anyone whose JavaScript did not run the old URL would serve this stub.
//
// HOW IT ACTUALLY REDIRECTS, measured on this tree, because three plausible explanations were wrong
// and the first drafts of these comments asserted the wrong ones.
//
//   1. "A static route prerenders redirect() into a 200." These routes did show as `○ /myaccount` in
//      `next build`, so the route type was static. That was not the cause of anything: adding
//      `dynamic = 'force-dynamic'` flips them to `ƒ` and the HTTP status does not change.
//   2. "It should be a 307 with a Location header." It is not. A document request and an RSC request
//      both answer 200, six times out of six.
//   3. "The redirect is baked into the page." It is not baked in -- the 200 body carries the
//      instruction explicitly, and that one line IS the whole response:
//
//        self.__next_f.push([1,"7:E{\"digest\":\"NEXT_REDIRECT;replace;/myaccount/overview;307;\"}"])
//
//      Next serializes the thrown redirect into the RSC payload and the CLIENT router performs the
//      move. The page renders no markup of its own.
//
// So the redirect is correct, and `force-dynamic` is kept because it stops `next build` from
// treating a redirect as prerenderable content -- which is what makes the reported route type honest
// rather than accidental.
//
// WHAT IT COST TO FIND OUT, recorded because the wrong turns are the ones worth keeping. An earlier
// draft of this comment claimed a real 3xx; a probe then measured status 200 and concluded the
// redirect was broken; `force-dynamic` was applied on that conclusion and changed nothing observable.
// The real false signal came from the audit harness, which reported "/myaccount stuck, empty h1" on 4
// of 6 navigations because settle() samples the document while the client router is still acting,
// and a redirect page is briefly EMPTY. The redirect was correct throughout.
import { redirect } from 'next/navigation';

export const dynamic = 'force-dynamic';

export default function MyAccountRedirect() {
  redirect('/myaccount/overview');
}
