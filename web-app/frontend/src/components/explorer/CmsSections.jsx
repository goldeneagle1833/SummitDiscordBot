import SiteText from './SiteText'
import { SectionGallery, SectionPicture } from './SectionImages'

/** Admin-written title/text/picture sections, as set in Edit site content. */
export default function CmsSections({ sections }) {
  return sections.map((sec, i) => (
    <section key={i} className="es-card p-4 sm:p-6">
      {sec.title && <h2 className="es-heading text-2xl font-bold mb-3">{sec.title}</h2>}
      {sec.images?.length === 1 && sec.body ? (
        <div className="grid grid-cols-1 [&>*]:min-w-0 md:grid-cols-[1.4fr_1fr] gap-5 items-start">
          <SiteText text={sec.body} />
          <SectionPicture src={sec.images[0]} />
        </div>
      ) : (
        <>
          <SiteText text={sec.body} />
          <SectionGallery images={sec.images} />
        </>
      )}
    </section>
  ))
}
