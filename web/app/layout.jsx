import './style.css';

export const metadata = {
  title: 'Can I actually apply? | Alumnx',
  description: 'Ask about Alumnx programs and check which jobs fit your circumstances.',
};

export default function Layout({ children }) {
  return <html lang="en"><body>{children}</body></html>;
}
